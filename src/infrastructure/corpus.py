"""Corpus retrieval infrastructure for TruthLens.

This module contains two retrieval implementations:

1. SimpleCorpusRetriever
   The original lightweight keyword-based retriever used as the Week-3
   baseline.

2. VectorCorpusRetriever
   The semantic retriever for Task 12.4. It embeds a query using the
   configured embedding client, compares that vector with the corpus
   embeddings stored in SQLite, ranks chunks using cosine similarity,
   and builds source-grounded context from the top-k results.

The keyword retriever is retained as a baseline rather than being replaced.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Protocol

from src.infrastructure.persistence import SqliteEmbeddingStore
from src.utils.metadata import NON_SOURCE_FILES, strip_metadata

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CORPUS_DIR = ROOT_DIR / "knowledge" / "corpus"
DEFAULT_EMBEDDING_DB = ROOT_DIR / "embeddings.db"

STOP_WORDS = {
    "a",
    "an",
    "and",
    "at",
    "by",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "the",
    "to",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "with",
}


def _normalize_tokens(value: str) -> list[str]:
    """Normalize text into searchable keyword tokens."""
    return [
        token
        for token in re.findall(r"[a-zA-Z0-9]+", value.lower())
        if token and token not in STOP_WORDS
    ]


# ---------------------------------------------------------------------------
# Keyword retrieval baseline
# ---------------------------------------------------------------------------


class SimpleCorpusRetriever:
    """Keyword-based retriever backed by a local public corpus.

    This retriever is retained as the original Week-3 baseline. It ranks
    documents using keyword overlap and an exact-phrase bonus.

    It does not use embeddings or the SQLite vector store.
    """

    def __init__(self, corpus_dir: str | Path | None = None):
        self.corpus_dir = Path(corpus_dir) if corpus_dir else DEFAULT_CORPUS_DIR
        self.documents = self._load_documents()

    def _load_documents(self) -> list[dict[str, Any]]:
        corpus_dir = Path(self.corpus_dir)
        files: list[Path] = []

        if corpus_dir.exists():
            files.extend(sorted(corpus_dir.rglob("*.md")))
            files.extend(sorted(corpus_dir.rglob("*.txt")))

        files = [path for path in files if path.name not in NON_SOURCE_FILES]

        if not files:
            return [
                {
                    "title": "Sample Uganda facts",
                    "source": "Public reference summary for capstone demo",
                    "url": "https://example.org/uganda-facts",
                    "text": (
                        "Kampala is the capital of Uganda and the largest city "
                        "in the country. Uganda is a landlocked country in East "
                        "Africa. Lake Victoria lies on its southern border. "
                        "The country gained independence in 1962 and has a "
                        "mixed economy driven by agriculture, services, and oil."
                    ),
                }
            ]

        documents: list[dict[str, Any]] = []

        for file_path in files:
            text = strip_metadata(file_path.read_text(encoding="utf-8"))
            if not text.strip():
                continue
            documents.append(
                {
                    "title": file_path.stem.replace("_", " ").title(),
                    "source": "Public reference summary for capstone demo",
                    "url": f"https://example.org/{file_path.stem}",
                    "text": text.strip(),
                }
            )

        return documents

    def search(
        self,
        query: str,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Search the baseline corpus using keyword overlap."""
        if not query or not query.strip():
            return []

        query_tokens = set(_normalize_tokens(query))
        if not query_tokens:
            return []

        scored: list[tuple[float, dict[str, Any]]] = []

        for document in self.documents:
            text = document["text"]
            tokens = set(_normalize_tokens(text))
            matches = [token for token in query_tokens if token in tokens]
            overlap = len(matches)
            phrase_bonus = 5 if query.lower() in text.lower() else 0
            score = overlap + phrase_bonus

            if overlap >= 2 or phrase_bonus:
                excerpt = self._best_excerpt(text, set(matches) or query_tokens)
                scored.append(
                    (
                        float(score),
                        {
                            "title": document["title"],
                            "source": document["source"],
                            "url": document["url"],
                            "text": excerpt,
                            "score": float(score),
                        },
                    )
                )

        scored.sort(key=lambda item: item[0], reverse=True)
        return [entry for _, entry in scored[: max(1, top_k)]]

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Alias for keyword search."""
        return self.search(query, top_k=top_k)

    def build_context(
        self,
        query: str,
        top_k: int = 5,
    ) -> str:
        """Build context from the keyword retrieval results."""
        matches = self.search(query, top_k=top_k)
        if not matches:
            return "No relevant evidence found in the controlled corpus."
        return "\n\n".join(f"[{item['source']}] {item['text']}" for item in matches)

    @staticmethod
    def _best_excerpt(
        text: str,
        query_tokens: set[str],
    ) -> str:
        """Return the sentence containing the strongest token overlap."""
        sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]
        if not sentences:
            return text[:400].strip()

        best_sentence = max(
            sentences,
            key=lambda sentence: sum(1 for token in query_tokens if token in _normalize_tokens(sentence)),
        )

        return best_sentence[:400]


# ---------------------------------------------------------------------------
# Semantic/vector retrieval
# ---------------------------------------------------------------------------


class EmbeddingClient(Protocol):
    """Minimal embedding interface required by VectorCorpusRetriever."""

    def embed(self, text: str) -> list[float]:
        """Return one embedding vector for the supplied text."""
        ...


class VectorCorpusRetriever:
    """Semantic retriever backed by the TruthLens SQLite embedding store."""

    def __init__(
        self,
        embedding_client: EmbeddingClient,
        db_path: str | Path = DEFAULT_EMBEDDING_DB,
    ):
        self.embedding_client = embedding_client
        self.db_path = Path(db_path)

    @staticmethod
    def _cosine_similarity(left: list[float], right: list[float]) -> float:
        """Return cosine similarity between two embedding vectors."""
        if len(left) != len(right):
            raise ValueError(f"embedding dimension mismatch: query={len(left)}, stored={len(right)}")

        dot_product = sum(left_value * right_value for left_value, right_value in zip(left, right))
        left_norm = math.sqrt(sum(value * value for value in left))
        right_norm = math.sqrt(sum(value * value for value in right))

        if left_norm == 0.0 or right_norm == 0.0:
            return 0.0

        return dot_product / (left_norm * right_norm)

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """Return the top-k corpus chunks by semantic similarity."""
        if not query or not query.strip():
            return []
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        if not self.db_path.exists():
            raise FileNotFoundError(f"embedding database not found: {self.db_path}")

        query_embedding = self.embedding_client.embed(query.strip())

        with SqliteEmbeddingStore(self.db_path) as store:
            chunks = store.all_chunks()
            metadata = store.get_meta()

        if not chunks:
            return []

        expected_dimensions = metadata.get("dimensions")
        if expected_dimensions is not None:
            expected = int(expected_dimensions)
            if len(query_embedding) != expected:
                raise ValueError(
                    "query embedding dimensions do not match the index: "
                    f"query={len(query_embedding)}, index={expected}"
                )

        scored: list[tuple[float, dict[str, Any]]] = []
        for chunk in chunks:
            stored_embedding = chunk["embedding"]
            score = self._cosine_similarity(query_embedding, stored_embedding)
            scored.append(
                (
                    score,
                    {
                        "id": chunk["id"],
                        "source": chunk["source"],
                        "heading_path": chunk["heading_path"],
                        "chunk_index": chunk["chunk_index"],
                        "text": chunk["text"],
                        "score": score,
                    },
                )
            )

        scored.sort(key=lambda item: item[0], reverse=True)
        limit = min(top_k, len(scored))

        return [result for _, result in scored[:limit]]

    def retrieve(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """Alias for semantic search."""
        return self.search(query, top_k=top_k)

    def build_context(self, query: str, top_k: int = 5) -> str:
        """Build source-grounded context from retrieved evidence chunks."""
        matches = self.search(query, top_k=top_k)
        if not matches:
            return "No relevant evidence found in the controlled corpus."

        sections: list[str] = []
        for item in matches:
            source = item["source"]
            chunk_index = item["chunk_index"]
            heading = item.get("heading_path") or ""
            provenance = f"{source} | chunk {chunk_index}"
            if heading:
                provenance += f" | {heading}"
            sections.append(f"[{provenance}]\n{item['text']}")

        return "\n\n".join(sections)
