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
from collections.abc import Callable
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
        self,
        corpus_dir: Path,
        *,
        force: bool = False,
        on_progress: Callable[..., None] | None = None,
    ) -> IndexJobResult:
        """Embed every changed source under `corpus_dir` into the store.

        Missing required metadata keys are collected via the injected prompter
        (if any) and written back into the source file.

        ``on_progress`` is an optional callback invoked with keyword events:
        ``start``, ``source_start``, ``source_done``, ``source_skip``, ``done``.

        Raises `IndexConfigError` when the store was previously indexed with a
        different model/dimensions and `force` is False, and `IndexingError`
        when no markdown sources are found.
        """
        def _emit(event: str, **payload: object) -> None:
            if on_progress is not None:
                on_progress(event, **payload)

        documents = self.reader.discover(corpus_dir)
        if not documents:
            raise IndexingError(f"no .md files found under {corpus_dir}")

        model = self.embedder.model
        dimensions = self.embedder.dimensions
        if dimensions is None:
            raise IndexingError(
                "embedder.dimensions is required for corpus indexing"
            )

        self.store.open()
        try:
            self._check_config(model=model, dimensions=dimensions, force=force)

            known = {} if force else self.store.file_hashes()
            embedded_sources = 0
            skipped_sources = 0
            inserted_chunks = 0
            now_utc = datetime.now(timezone.utc).isoformat()
            total = len(documents)

            _emit(
                "start",
                corpus_dir=str(corpus_dir),
                model=model,
                dimensions=dimensions,
                force=force,
                total_sources=total,
            )

            for index, document in enumerate(documents, start=1):
                document = self._collect_metadata(corpus_dir, document)
                path = document.relative_path
                content_hash = _content_hash(document.text)

                if known.get(path) == content_hash:
                    skipped_sources += 1
                    _emit(
                        "source_skip",
                        index=index,
                        total=total,
                        path=path,
                        reason="unchanged",
                    )
                    continue

                chunks = self.chunker.chunk(document.text)
                if not chunks:
                    skipped_sources += 1
                    _emit(
                        "source_skip",
                        index=index,
                        total=total,
                        path=path,
                        reason="no_chunks",
                    )
                    continue

                progress = None if force else self.store.source_progress(path)
                already: set[int] = set()
                resuming = False
                pending = None if progress is None else progress.get("pending_hash")
                # Resume when the pending hash matches, or when a legacy
                # interrupted row has chunks but an empty marker.
                if progress is not None and pending in (content_hash, ""):
                    already = set(progress.get("chunk_indices") or set())
                    resuming = bool(already)
                    self.store.begin_source(
                        source=path,
                        content_hash=content_hash,
                        indexed_at=now_utc,
                        metadata=document.metadata,
                        original_text=document.original_text,
                        clear=False,
                    )
                else:
                    self.store.begin_source(
                        source=path,
                        content_hash=content_hash,
                        indexed_at=now_utc,
                        metadata=document.metadata,
                        original_text=document.original_text,
                        clear=True,
                    )

                _emit(
                    "source_start",
                    index=index,
                    total=total,
                    path=path,
                    chunk_count=len(chunks),
                    resume_from=len(already),
                    resuming=resuming,
                    source_id=document.metadata.get("source_id", ""),
                    title=document.metadata.get("title", ""),
                )

                newly_written = 0
                embed_one = getattr(self.embedder, "embed", None)

                def _persist(chunk_index: int, chunk: str, vector: list[float]) -> None:
                    nonlocal newly_written
                    self.store.append_chunk(
                        source=path,
                        chunk_index=chunk_index,
                        text=chunk,
                        embedding=vector,
                        model=model,
                        dimensions=dimensions,
                        indexed_at=now_utc,
                    )
                    newly_written += 1

                if not callable(embed_one):
                    # Only embed missing indices when falling back to embed_many.
                    missing = [
                        (chunk_index, chunk)
                        for chunk_index, chunk in enumerate(chunks)
                        if chunk_index not in already
                    ]
                    if missing:
                        vectors = self.embedder.embed_many(
                            [chunk for _, chunk in missing]
                        )
                        for (chunk_index, chunk), vector in zip(missing, vectors):
                            _persist(chunk_index, chunk, vector)
                            _emit(
                                "embed_progress",
                                index=index,
                                total=total,
                                path=path,
                                done=chunk_index + 1,
                                chunk_count=len(chunks),
                            )
                    else:
                        _emit(
                            "embed_progress",
                            index=index,
                            total=total,
                            path=path,
                            done=len(chunks),
                            chunk_count=len(chunks),
                        )
                else:
                    for chunk_index, chunk in enumerate(chunks):
                        if chunk_index in already:
                            _emit(
                                "embed_progress",
                                index=index,
                                total=total,
                                path=path,
                                done=chunk_index + 1,
                                chunk_count=len(chunks),
                            )
                            continue
                        vector = embed_one(chunk)
                        _persist(chunk_index, chunk, vector)
                        _emit(
                            "embed_progress",
                            index=index,
                            total=total,
                            path=path,
                            done=chunk_index + 1,
                            chunk_count=len(chunks),
                        )

                self.store.finalize_source(source=path, content_hash=content_hash)
                embedded_sources += 1
                inserted_chunks += newly_written
                _emit(
                    "source_done",
                    index=index,
                    total=total,
                    path=path,
                    chunk_count=len(chunks),
                    newly_written=newly_written,
                    resumed=resuming,
                )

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

        result = IndexJobResult(
            embedded_sources=embedded_sources,
            skipped_sources=skipped_sources,
            inserted_chunks=inserted_chunks,
            pruned_sources=pruned,
            total_chunks=total_chunks,
        )
        _emit("done", result=result, model=model, dimensions=dimensions)
        return result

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
