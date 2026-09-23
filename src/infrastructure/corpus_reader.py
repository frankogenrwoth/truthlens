"""Corpus directory scanning for the indexing pipeline.

`CorpusDirReader` implements the `CorpusReader` port: it discovers markdown
sources under a directory and reads their text for the indexer to chunk and
embed.
"""

from __future__ import annotations

from pathlib import Path

from src.application.interfaces import CorpusReader
from src.domain.models import CorpusDocument
from src.utils.metadata import NON_SOURCE_FILES, parse_metadata, set_metadata_header


class CorpusDirReader:
    """Reads all `.md` files under a corpus directory, in sorted order."""

    def discover(self, corpus_dir: Path) -> list[CorpusDocument]:
        """Return every markdown source with its text, sorted by path.

        Corpus-management documents (README, source register) are excluded.
        Each source's `[{metadata ... }]` header is parsed out: `text` carries
        the body (never chunked with metadata), `metadata` the parsed header,
        and `original_text` the raw file content.

        Raises `ValueError` when `corpus_dir` is not a directory.
        """
        if not corpus_dir.is_dir():
            raise ValueError(f"corpus directory not found: {corpus_dir}")

        documents: list[CorpusDocument] = []
        for path in sorted(p for p in corpus_dir.rglob("*.md") if p.is_file()):
            if path.name in NON_SOURCE_FILES:
                continue
            relative = path.relative_to(corpus_dir).as_posix()
            raw = path.read_text(encoding="utf-8")
            metadata, body = parse_metadata(raw)
            documents.append(
                CorpusDocument(
                    relative_path=relative,
                    text=body,
                    metadata=metadata,
                    original_text=raw,
                )
            )
        return documents

    def save_metadata(
        self, corpus_dir: Path, relative_path: str, metadata: dict[str, str]
    ) -> str:
        """Rewrite the header of `corpus_dir/relative_path` with `metadata`.

        Returns the new file content so the caller can persist the exact raw
        text alongside the embeddings.
        """
        path = corpus_dir / Path(relative_path)
        raw = path.read_text(encoding="utf-8")
        updated = set_metadata_header(raw, metadata)
        path.write_text(updated, encoding="utf-8")
        return updated
