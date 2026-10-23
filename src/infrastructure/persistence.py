"""SQLite stores shared by the indexing pipeline and the retrieval layer.

`SqliteEmbeddingStore` is the persistence backend for the vector store:
the corpus indexing pipeline (scripts/index_corpus.py, Task 12.3) writes
chunk text and embeddings here, and the Week-3 retriever
(src/infrastructure/corpus.py, Task 12.4) reads the same rows for
cosine-similarity search.

Storage model:

- `chunks`   one row per embedded chunk: its text, packed embedding, model,
             dimensions, content hash, and the `source` it came from. An
             embedding therefore always points at its source path.
- `sources`  one row per source document: its parsed `[{metadata ... }]`
             header (JSON), the original file text, content hash, and
             indexed_at. `chunks.source` joins to `sources.source`, so any
             embedding can be traced back to its full source metadata and
             original text.
- `index_meta` key/value configuration (model, dimensions, corpus dir) so the
             indexer can detect configuration drift.

Embeddings are stored as packed little-endian float32 BLOBs (4 bytes per
dimension). The `index_meta` table records the configuration the store was
indexed under (model, dimensions, corpus dir) so the indexer can detect
configuration drift before mixing incompatible embedding spaces.
"""

from __future__ import annotations

import json
import sqlite3
import struct
from array import array
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    heading_path TEXT NOT NULL DEFAULT '',
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    embedding BLOB NOT NULL,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    indexed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);
CREATE INDEX IF NOT EXISTS idx_chunks_hash ON chunks(content_hash);

CREATE TABLE IF NOT EXISTS sources (
    source TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    metadata TEXT NOT NULL,
    original_text TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    indexed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS index_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


_PARTIAL_PREFIX = "partial:"


def _pack_embedding(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def _unpack_embedding(blob: bytes) -> array:
    # `array` keeps the vector at 4 bytes/dimension instead of materialising
    # one Python float object per value. A 3,072-dimension corpus of a few
    # thousand chunks otherwise costs hundreds of MB just to decode, which
    # matters on a small hosted instance.
    vector = array("f")
    vector.frombytes(blob)
    return vector


def _is_complete_hash(value: str) -> bool:
    return bool(value) and not value.startswith(_PARTIAL_PREFIX)


def _pending_hash(value: str) -> str | None:
    if value.startswith(_PARTIAL_PREFIX):
        return value[len(_PARTIAL_PREFIX) :]
    return None


class SqliteEmbeddingStore(AbstractContextManager["SqliteEmbeddingStore"]):
    """SQLite-backed store of chunk text and embeddings.

    Opens and creates the schema lazily on `open()`; use it as a context
    manager (or call `open()`/`close()` explicitly). Embeds are never
    computed here — callers write already-embedded vectors.

    Example:

        with SqliteEmbeddingStore("embeddings.db") as store:
            store.set_meta(model="gemini-embedding-2", dimensions=3072)
            store.replace_source(
                source="notes/foo.md",
                content_hash="<sha256>",
                rows=[{"heading_path": "", "chunk_index": 0,
                       "text": "...", "embedding": [0.1, ...]}],
                model="gemini-embedding-2",
                dimensions=3072,
                indexed_at="2026-...",
                metadata={"source_id": "foo", "title": "Foo"},
                original_text="# Foo\n\n...",
            )
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None

    # --- lifecycle ---------------------------------------------------------

    def __enter__(self) -> SqliteEmbeddingStore:
        self.open()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
        return None

    def open(self) -> None:
        """Create the parent dir and schema, then connect."""
        if self._conn is not None:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        self._conn = conn

    def close(self) -> None:
        """Commit and close the connection. Idempotent."""
        if self._conn is not None:
            self._conn.commit()
            self._conn.close()
            self._conn = None

    @property
    def _raw(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError(
                "SqliteEmbeddingStore is not open — use it as a context "
                "manager or call open() first"
            )
        return self._conn

    # --- index metadata (configuration drift detection) ---------------------

    def get_meta(self) -> dict[str, str]:
        """Return recorded index configuration as {key: value}."""
        rows = self._raw.execute("SELECT key, value FROM index_meta").fetchall()
        return {row["key"]: row["value"] for row in rows}

    def set_meta(self, **values: Any) -> None:
        """Upsert one or more index-configuration keys."""
        for key, value in values.items():
            self._raw.execute(
                "INSERT INTO index_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    # --- chunk reads / writes ----------------------------------------------

    def file_hashes(self) -> dict[str, str]:
        """Return {source: content_hash} for every *completed* source.

        In-progress sources use a ``partial:<hash>`` marker and are omitted so
        they can be resumed instead of treated as finished.
        """
        rows = self._raw.execute(
            "SELECT source, content_hash FROM sources"
        ).fetchall()
        return {
            row["source"]: row["content_hash"]
            for row in rows
            if _is_complete_hash(row["content_hash"])
        }

    def source_progress(self, source: str) -> dict[str, Any] | None:
        """Return resume state for an incomplete source, else ``None``.

        Completed sources and unknown paths return ``None``. Incomplete rows
        include ``pending_hash`` (the content hash being indexed) and the set
        of ``chunk_indices`` already written.
        """
        row = self._raw.execute(
            "SELECT content_hash FROM sources WHERE source = ?",
            (source,),
        ).fetchone()
        if row is None:
            return None
        pending = _pending_hash(row["content_hash"])
        if pending is None:
            # Legacy interrupted rows used an empty hash — treat any chunks as
            # resumable only when we cannot prove completion.
            if row["content_hash"] == "":
                indices = self._raw.execute(
                    "SELECT chunk_index FROM chunks WHERE source = ? "
                    "ORDER BY chunk_index",
                    (source,),
                ).fetchall()
                if not indices:
                    return None
                return {
                    "pending_hash": "",
                    "chunk_indices": {
                        int(item["chunk_index"]) for item in indices
                    },
                }
            return None
        indices = self._raw.execute(
            "SELECT chunk_index FROM chunks WHERE source = ? "
            "ORDER BY chunk_index",
            (source,),
        ).fetchall()
        return {
            "pending_hash": pending,
            "chunk_indices": {int(item["chunk_index"]) for item in indices},
        }

    def replace_source(
        self,
        *,
        source: str,
        content_hash: str,
        rows: list[dict[str, Any]],
        model: str,
        dimensions: int,
        indexed_at: str,
        metadata: dict[str, str] | None = None,
        original_text: str = "",
    ) -> int:
        """Atomically replace all chunks for `source` and return their count.

        `rows` is a list of dicts with `heading_path`, `chunk_index`,
        `text` and `embedding` (a `list[float]`; packed by the store).

        The source's parsed `metadata` (the `[{metadata ... }]` header) and
        `original_text` are upserted into `sources`, so every chunk row in
        `source` can be joined back to the source metadata and full text.
        """
        self.begin_source(
            source=source,
            content_hash=content_hash,
            indexed_at=indexed_at,
            metadata=metadata or {},
            original_text=original_text,
            clear=True,
        )
        for row in rows:
            self.append_chunk(
                source=source,
                chunk_index=row["chunk_index"],
                text=row["text"],
                embedding=row["embedding"],
                model=model,
                dimensions=dimensions,
                indexed_at=indexed_at,
                heading_path=row.get("heading_path", ""),
            )
        self.finalize_source(source=source, content_hash=content_hash)
        return len(rows)

    def begin_source(
        self,
        *,
        source: str,
        content_hash: str,
        indexed_at: str,
        metadata: dict[str, str] | None = None,
        original_text: str = "",
        clear: bool = True,
    ) -> None:
        """Prepare ``source`` for indexing (optionally clearing old chunks).

        Stores ``partial:<content_hash>`` until ``finalize_source`` so a crash
        mid-file can resume against the same document hash.
        """
        metadata = metadata or {}
        marker = f"{_PARTIAL_PREFIX}{content_hash}"
        try:
            if clear:
                self._raw.execute("DELETE FROM chunks WHERE source = ?", (source,))
            self._raw.execute(
                "INSERT INTO sources "
                "(source, title, metadata, original_text, content_hash, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(source) DO UPDATE SET "
                "  title = excluded.title, "
                "  metadata = excluded.metadata, "
                "  original_text = excluded.original_text, "
                "  content_hash = excluded.content_hash, "
                "  indexed_at = excluded.indexed_at",
                (
                    source,
                    metadata.get("title", ""),
                    json.dumps(metadata, ensure_ascii=False),
                    original_text,
                    marker,
                    indexed_at,
                ),
            )
            self._raw.commit()
        except Exception:
            self._raw.rollback()
            raise

    def append_chunk(
        self,
        *,
        source: str,
        chunk_index: int,
        text: str,
        embedding: list[float],
        model: str,
        dimensions: int,
        indexed_at: str,
        heading_path: str = "",
    ) -> None:
        """Persist one embedded chunk and commit immediately."""
        try:
            self._raw.execute(
                "DELETE FROM chunks WHERE source = ? AND chunk_index = ?",
                (source, chunk_index),
            )
            self._raw.execute(
                "INSERT INTO chunks "
                "(source, heading_path, chunk_index, text, embedding, "
                " model, dimensions, content_hash, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)",
                (
                    source,
                    heading_path,
                    chunk_index,
                    text,
                    _pack_embedding(embedding),
                    model,
                    dimensions,
                    indexed_at,
                ),
            )
            self._raw.commit()
        except Exception:
            self._raw.rollback()
            raise

    def finalize_source(self, *, source: str, content_hash: str) -> None:
        """Mark a source complete so incremental indexing can skip it later."""
        try:
            self._raw.execute(
                "UPDATE chunks SET content_hash = ? WHERE source = ?",
                (content_hash, source),
            )
            self._raw.execute(
                "UPDATE sources SET content_hash = ? WHERE source = ?",
                (content_hash, source),
            )
            self._raw.commit()
        except Exception:
            self._raw.rollback()
            raise

    def delete_sources_not_in(self, sources: set[str]) -> int:
        """Delete chunks (and source records) absent from `sources`; return
        chunk rows removed.

        Passing an empty set deletes everything — the caller is expected to
        guard against empty corpora before calling.
        """
        if not sources:  # pragma: no cover - guarded by the CLI
            cursor = self._raw.execute("DELETE FROM chunks")
            self._raw.execute("DELETE FROM sources")
            return cursor.rowcount
        placeholders = ",".join("?" for _ in sources)
        ordered = sorted(sources)
        cursor = self._raw.execute(
            f"DELETE FROM chunks WHERE source NOT IN ({placeholders})",
            ordered,
        )
        removed = cursor.rowcount
        self._raw.execute(
            f"DELETE FROM sources WHERE source NOT IN ({placeholders})",
            ordered,
        )
        self._raw.commit()
        return removed

    def get_source(self, source: str) -> dict[str, Any] | None:
        """Return a source record with parsed `metadata` and `original_text`."""
        row = self._raw.execute(
            "SELECT source, title, metadata, original_text, content_hash, "
            "       indexed_at "
            "FROM sources WHERE source = ?",
            (source,),
        ).fetchone()
        if row is None:
            return None
        return {
            "source": row["source"],
            "title": row["title"],
            "metadata": json.loads(row["metadata"]),
            "original_text": row["original_text"],
            "content_hash": row["content_hash"],
            "indexed_at": row["indexed_at"],
        }

    def all_chunks(
        self, *, include_original_text: bool = False
    ) -> list[dict[str, Any]]:
        """Return every chunk (with decoded embedding) in reading order.

        Read path for the Week-3 retriever: caller runs similarity scoring
        over the returned `embedding` arrays locally. Each chunk carries its
        `metadata` (parsed source header) and, when explicitly requested,
        `original_text` (the full source document) joined from `sources`.

        `original_text` is off by default because it repeats a whole source
        document on every chunk row. A 5,000-chunk corpus can hold gigabytes
        of duplicated strings if every caller asks for it; a ranking pass
        only needs the embedding and the metadata.
        """
        original_column = ", s.original_text" if include_original_text else ""
        rows = self._raw.execute(
            "SELECT c.id, c.source, c.heading_path, c.chunk_index, c.text, "
            "       c.embedding, c.model, c.dimensions, c.content_hash, "
            f"       s.title, s.metadata{original_column} "
            "FROM chunks c LEFT JOIN sources s ON s.source = c.source "
            "ORDER BY c.source, c.chunk_index"
        ).fetchall()
        return [
            {
                "id": row["id"],
                "source": row["source"],
                "heading_path": row["heading_path"],
                "chunk_index": row["chunk_index"],
                "text": row["text"],
                "embedding": _unpack_embedding(row["embedding"]),
                "model": row["model"],
                "dimensions": row["dimensions"],
                "content_hash": row["content_hash"],
                "title": row["title"] or "",
                "metadata": json.loads(row["metadata"] or "{}"),
                "original_text": (
                    row["original_text"] or "" if include_original_text else ""
                ),
            }
            for row in rows
        ]

    def count(self) -> int:
        """Return the number of stored chunks."""
        row = self._raw.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()
        return int(row["n"]) if row is not None else 0