"""Corpus directory scanning for the indexing pipeline.

`CorpusDirReader` implements the `CorpusReader` port: it discovers markdown
sources under a directory and reads their text for the indexer to chunk and
embed. Converted sources that carry no `[{metadata ... }]` header (everything
under `knowledge/processed/`) are grounded from the CSV source register
instead, matched by the filename's `TL-###` prefix.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

from src.application.interfaces import CorpusReader
from src.domain.models import CorpusDocument
from src.utils.metadata import NON_SOURCE_FILES, parse_metadata, set_metadata_header

# CSV register column -> metadata key (see src/utils/metadata.py).
_REGISTER_FIELDS = (
    ("source_id", "Doc_ID"),
    ("title", "Title"),
    ("source_org", "Source Organisation"),
    ("source_url", "Source URL"),
    ("published", "Publication Date"),
    ("document_type", "Document Type"),
    ("credibility_tier", "Credibility Tier"),
    ("corpus_area", "Corpus Area"),
    ("rag_role", "RAG Role"),
    ("related_doc_id", "Related Document ID"),
)

# Register values normalised to the header's lowercase style.
_LOWER_KEYS = {"document_type", "corpus_area", "rag_role"}


class CorpusDirReader:
    """Reads all `.md` files under a corpus directory, in sorted order.

    When `register_csv` is given, its rows provide metadata for files lacking
    a `[{metadata ... }]` header; a header written on the file always wins.
    """

    def __init__(self, register_csv: Path | None = None) -> None:
        self._register = self._load_register(register_csv) if register_csv else {}

    def register_sources(self) -> list[dict[str, str]]:
        """Return the source register's rows, in register order.

        The register is the provenance record for the controlled corpus:
        which document, from which organisation, published when, and what
        it is trusted for. Each row carries the same metadata keys the
        reader attaches to a document it discovers.

        Returns an empty list when the reader was built without a
        register.
        """
        return [dict(row) for row in self._register.values()]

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
            register_row = self._register.get(_doc_id(path.stem), {})
            if register_row:
                metadata = {**register_row, **metadata}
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

    @staticmethod
    def _load_register(path: Path) -> dict[str, dict[str, str]]:
        """Read the CSV register keyed by Doc_ID (TL-###). Raises when missing."""
        if not path.is_file():
            raise ValueError(f"source register not found: {path}")
        rows: dict[str, dict[str, str]] = {}
        with path.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                doc_id = (row.get("Doc_ID") or "").strip()
                if doc_id:
                    rows[doc_id] = _register_metadata(row)
        return rows


def _doc_id(stem: str) -> str:
    """Doc_ID prefix of a converted filename, e.g. ``TL-005_...`` -> ``TL-005``."""
    return stem.split("_", 1)[0]


def _register_metadata(row: dict[str, str]) -> dict[str, str]:
    """Map one register row to metadata keys, skipping empty cells."""
    metadata: dict[str, str] = {}
    for key, column in _REGISTER_FIELDS:
        value = (row.get(column) or "").strip()
        if not value:
            continue
        if key in _LOWER_KEYS:
            value = value.lower()
        elif key == "credibility_tier":
            value = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
        metadata[key] = value
    return metadata
