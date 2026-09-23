"""IndexCorpusUseCase — drive the corpus indexing pipeline.

Walks a corpus directory of markdown sources (via the injected
`CorpusReader`), chunks each source (via `Chunker`), embeds the chunks
(via `Embedder`), and persists chunk text + vectors (via `VectorStore`).

Incremental indexing only re-embeds sources whose content changed since the
last run; `force=True` rebuilds every source. The store records its index
configuration (model, dimensions) and the indexer refuses to mix incompatible
embedding spaces by raising `IndexConfigError`.

Required metadata keys missing from a source's `[{metadata ... }]` header are
collected interactively via the injected `MetadataPrompter`, written back into
the source file, and stored with the embeddings. When no prompter is injected
(or the user skips), the key is left empty.

The CLI (scripts/index_corpus.py) is a thin shell over this usecase; it owns
arg parsing and maps raised `IndexingError`s to exit codes.
"""

from __future__ import annotations

import dataclasses
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from src.application.interfaces import (
    METADATA_KEY_HINTS,
    REQUIRED_METADATA_KEYS,
    Chunker,
    CorpusReader,
    Embedder,
    MetadataPrompter,
    VectorStore,
)
from src.domain.models import CorpusDocument, IndexJobResult

_CONFIG_KEYS = ("model", "dimensions")


class IndexingError(Exception):
    """Base error raised by the corpus indexing usecase."""


class IndexConfigError(IndexingError):
    """Raised when the store was indexed under an incompatible configuration."""


class IndexCorpusUseCase:
    """Indexes a markdown corpus into the configured vector store."""

    def __init__(
        self,
        *,
        reader: CorpusReader,
        chunker: Chunker,
        embedder: Embedder,
        store: VectorStore,
        prompter: MetadataPrompter | None = None,
    ) -> None:
        self.reader = reader
        self.chunker = chunker
        self.embedder = embedder
        self.store = store
        self.prompter = prompter

    def execute(
        self, corpus_dir: Path, *, force: bool = False
    ) -> IndexJobResult:
        """Embed every changed source under `corpus_dir` into the store.

        Missing required metadata keys are collected via the injected prompter
        (if any) and written back into the source file.

        Raises `IndexConfigError` when the store was previously indexed with a
        different model/dimensions and `force` is False, and `IndexingError`
        when no markdown sources are found.
        """
        documents = self.reader.discover(corpus_dir)
        if not documents:
            raise IndexingError(f"no .md files found under {corpus_dir}")

        model = self.embedder.model
        dimensions = self.embedder.dimensions

        self.store.open()
        try:
            self._check_config(model=model, dimensions=dimensions, force=force)

            known = {} if force else self.store.file_hashes()
            embedded_sources = 0
            skipped_sources = 0
            inserted_chunks = 0
            now_utc = datetime.now(timezone.utc).isoformat()

            for document in documents:
                document = self._collect_metadata(corpus_dir, document)
                path = document.relative_path
                content_hash = _content_hash(document.text)

                if known.get(path) == content_hash:
                    skipped_sources += 1
                    continue

                chunks = self.chunker.chunk(document.text)
                if not chunks:
                    skipped_sources += 1
                    continue

                vectors = self.embedder.embed_many(chunks)
                rows = [
                    {
                        "heading_path": "",
                        "chunk_index": index,
                        "text": chunk,
                        "embedding": vectors[index],
                    }
                    for index, chunk in enumerate(chunks)
                ]
                self.store.replace_source(
                    source=path,
                    content_hash=content_hash,
                    rows=rows,
                    model=model,
                    dimensions=dimensions,
                    indexed_at=now_utc,
                    metadata=document.metadata,
                    original_text=document.original_text,
                )
                embedded_sources += 1
                inserted_chunks += len(rows)

            live_sources = {doc.relative_path for doc in documents}
            pruned = self.store.delete_sources_not_in(live_sources)
            self.store.set_meta(
                model=model,
                dimensions=dimensions,
                corpus_dir=str(corpus_dir),
            )
            total_chunks = self.store.count()
        finally:
            self.store.close()

        return IndexJobResult(
            embedded_sources=embedded_sources,
            skipped_sources=skipped_sources,
            inserted_chunks=inserted_chunks,
            pruned_sources=pruned,
            total_chunks=total_chunks,
        )

    def _check_config(
        self, *, model: str, dimensions: int | None, force: bool
    ) -> None:
        meta = self.store.get_meta()
        if not meta or force:
            return
        current = {
            "model": model,
            "dimensions": str(dimensions) if dimensions is not None else "<unknown>",
        }
        drift = {
            key: (meta[key] if key in meta else "<missing>")
            for key in _CONFIG_KEYS
            if current[key] != meta.get(key)
        }
        if drift:
            raise IndexConfigError(
                "the vector store was indexed with a different configuration, "
                f"but a new one was requested: {drift}. Embedding spaces are not "
                "interoperable across models — re-run with force=True to rebuild "
                "every embedding."
            )

    def _collect_metadata(
        self, corpus_dir: Path, document: CorpusDocument
    ) -> CorpusDocument:
        """Fill missing required metadata via the prompter and persist it.

        Returns the document with merged metadata and a refreshed
        `original_text` reflecting the rewritten header. When no prompter is
        injected (or the user skips a key) the value is left empty.
        """
        if self.prompter is None:
            return document

        missing = [
            key
            for key in REQUIRED_METADATA_KEYS
            if not document.metadata.get(key, "").strip()
        ]
        if not missing:
            return document

        prompted = {}
        for key in missing:
            value = self.prompter.prompt(
                document.relative_path,
                key,
                hint=METADATA_KEY_HINTS.get(key, ""),
            )
            if value:
                prompted[key] = value

        if not prompted:
            return document

        merged = {**document.metadata, **prompted}
        original_text = self.reader.save_metadata(
            corpus_dir, document.relative_path, merged
        )
        return dataclasses.replace(
            document, metadata=merged, original_text=original_text
        )


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
