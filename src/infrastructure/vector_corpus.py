"""Embeddings-db-backed corpus retriever.

`EmbeddingCorpusRetriever` replaces the keyword matcher for the Week-3
retrieval layer: it reads the chunk text + vectors written by the indexing
pipeline (`scripts/index_corpus.py` → `SqliteEmbeddingStore`), embeds the
query with the same embedder used to index, and ranks chunks by cosine
similarity. Every result carries source metadata so the pipeline can attach
provenance and citations.

The store's `index_meta` configuration (model, dimensions) is checked before
searching so the query embedding space always matches the indexed one — the
same drift guard the indexer enforces on writes.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from src.application.interfaces import Embedder
from src.infrastructure.persistence import SqliteEmbeddingStore


def _cosine(a: list[float], b: list[float]) -> float:
    norm_a = math.sqrt(sum(value * value for value in a)) or 1.0
    norm_b = math.sqrt(sum(value * value for value in b)) or 1.0
    return sum(x * y for x, y in zip(a, b)) / (norm_a * norm_b)


class EmbeddingCorpusRetriever:
    """Ranks indexed corpus chunks against a query by cosine similarity."""

    def __init__(
        self,
        *,
        store: SqliteEmbeddingStore,
        embedder: Embedder,
    ) -> None:
        self.store = store
        self.embedder = embedder

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """Return the `top_k` most similar chunks to `query`.

        Each result is a dict with `title`, `source`, `url`, `chunk_index`,
        `heading_path`, `text`, `score`, and `metadata`.
        (cosine similarity in [0, 1]) so pipeline nodes consume the
        same shape as the previous keyword retriever. Returns `[]` when the
        store is missing, empty, or indexed under a different configuration —
        never raises at query time.
        """
        if not query or not query.strip():
            return []
        if not Path(self.store.db_path).exists():
            return []

        self.store.open()
        try:
            meta = self.store.get_meta()
            if meta and (
                meta.get("model") != self.embedder.model
                or meta.get("dimensions") != str(self.embedder.dimensions)
            ):
                return []
            chunks = self.store.all_chunks()
        finally:
            self.store.close()

        if not chunks:
            return []

        query_vector = self.embedder.embed(query)
        scored: list[tuple[float, dict[str, Any]]] = []
        for chunk in chunks:
            metadata = chunk.get("metadata") or {}
            score = _cosine(query_vector, chunk["embedding"])
            scored.append(
                (
                    score,
                    {
                        "title": (
                            metadata.get("title")
                            or chunk.get("title")
                            or Path(chunk["source"]).stem.replace("_", " ").title()
                        ),
                        "source": (
                            metadata.get("source_org")
                            or metadata.get("source")
                            or chunk["source"]
                        ),
                        "url": metadata.get("source_url"),
                        "chunk_index": chunk["chunk_index"],
                        "heading_path": chunk.get("heading_path") or "",
                        "text": chunk["text"],
                        "score": score,
                        "metadata": metadata,
                    },
                )
            )

        scored.sort(key=lambda item: item[0], reverse=True)
        return [entry for _, entry in scored[: max(1, top_k)]]