"""SQLite stores shared by the indexing pipeline and the retrieval layer.

`SqliteEmbeddingStore` is the persistence backend for the vector store:
the corpus indexing pipeline (scripts/index_corpus.py, Task 12.3) writes
chunk text and embeddings here, and the Week-3 retriever
(src/infrastructure/corpus.py, Task 12.4) reads the same rows for
cosine-similarity search.

Embeddings are stored as packed little-endian float32 BLOBs (4 bytes per
dimension). The `index_meta` table records the configuration the store was
indexed under (model, dimensions, corpus dir) so the indexer can detect
configuration drift before mixing incompatible embedding spaces.
"""

from __future__ import annotations

import sqlite3
import struct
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

CREATE TABLE IF NOT EXISTS index_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _pack_embedding(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def _unpack_embedding(blob: bytes) -> list[float]:
    return list(struct.unpack(f"<{len(blob) // 4}f", blob))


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
        conn = sqlite3.connect(self.db_path)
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
        """Return {source: content_hash} for every source with stored chunks."""
        rows = self._raw.execute(
            "SELECT source, MAX(content_hash) AS content_hash "
            "FROM chunks GROUP BY source"
        ).fetchall()
        return {row["source"]: row["content_hash"] for row in rows}

    def replace_source(
        self,
        *,
        source: str,
        content_hash: str,
        rows: list[dict[str, Any]],
        model: str,
        dimensions: int,
        indexed_at: str,
    ) -> int:
        """Atomically replace all chunks for `source` and return their count.

        `rows` is a list of dicts with `heading_path`, `chunk_index`,
        `text` and `embedding` (a `list[float]`; packed by the store).
        """
        try:
            self._raw.execute("DELETE FROM chunks WHERE source = ?", (source,))
            self._raw.executemany(
                "INSERT INTO chunks "
                "(source, heading_path, chunk_index, text, embedding, "
                " model, dimensions, content_hash, indexed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        source,
                        row.get("heading_path", ""),
                        row["chunk_index"],
                        row["text"],
                        _pack_embedding(row["embedding"]),
                        model,
                        dimensions,
                        content_hash,
                        indexed_at,
                    )
                    for row in rows
                ],
            )
            self._raw.commit()
        except Exception:
            self._raw.rollback()
            raise
        return len(rows)

    def delete_sources_not_in(self, sources: set[str]) -> int:
        """Delete chunks for sources absent from `sources`; return rows removed.

        Passing an empty set deletes every chunk — the caller is expected to
        guard against empty corpora before calling.
        """
        if not sources:  # pragma: no cover - guarded by the CLI
            cursor = self._raw.execute("DELETE FROM chunks")
            return cursor.rowcount
        placeholders = ",".join("?" for _ in sources)
        cursor = self._raw.execute(
            f"DELETE FROM chunks WHERE source NOT IN ({placeholders})",
            sorted(sources),
        )
        return cursor.rowcount

    def all_chunks(self) -> list[dict[str, Any]]:
        """Return every chunk (with decoded embedding) in reading order.

        Read path for the Week-3 retriever: caller runs similarity scoring
        over the returned `embedding` lists locally.
        """
        rows = self._raw.execute(
            "SELECT id, source, heading_path, chunk_index, text, embedding, "
            "       model, dimensions, content_hash "
            "FROM chunks ORDER BY source, chunk_index"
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
            }
            for row in rows
        ]

    def count(self) -> int:
        """Return the number of stored chunks."""
        row = self._raw.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()
        return int(row["n"]) if row is not None else 0