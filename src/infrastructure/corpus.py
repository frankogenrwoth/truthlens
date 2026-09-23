"""Simple weekend-3 corpus retriever.

This is intentionally lightweight: it loads a small local corpus from the
project's knowledge directory and ranks passages by keyword overlap. The goal is
not to replace a full vector store, but to provide a working retrieval layer with
clear source provenance for the capstone's Week 3 milestone.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from src.utils.metadata import NON_SOURCE_FILES, strip_metadata

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CORPUS_DIR = ROOT_DIR / "knowledge" / "corpus"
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
    return [
        token
        for token in re.findall(r"[a-zA-Z0-9]+", value.lower())
        if token and token not in STOP_WORDS
    ]


class SimpleCorpusRetriever:
    """Keyword-based retriever backed by a local public corpus."""

    def __init__(self, corpus_dir: str | Path | None = None):
        self.corpus_dir = Path(corpus_dir) if corpus_dir else DEFAULT_CORPUS_DIR
        self.documents = self._load_documents()

    def _load_documents(self) -> list[dict[str, Any]]:
        corpus_dir = Path(self.corpus_dir)
        files = []
        if corpus_dir.exists():
            files.extend(sorted(corpus_dir.glob("*.md")))
            files.extend(sorted(corpus_dir.glob("*.txt")))

        # Exclude README and source register from retrieval results.
        files = [path for path in files if path.name not in NON_SOURCE_FILES]

        if not files:
            return [
                {
                    "title": "Sample Uganda facts",
                    "source": "Public reference summary for capstone demo",
                    "url": "https://example.org/uganda-facts",
                    "text": "Kampala is the capital of Uganda and the largest city in the country. Uganda is a landlocked country in East Africa. Lake Victoria lies on its southern border. The country gained independence in 1962 and has a mixed economy driven by agriculture, services, and oil.",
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

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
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
        return [entry for _, entry in scored[:max(1, top_k)]]

    def retrieve(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        return self.search(query, top_k=top_k)

    def build_context(self, query: str, top_k: int = 5) -> str:
        matches = self.search(query, top_k=top_k)
        if not matches:
            return "No relevant evidence found in the controlled corpus."
        return "\n\n".join(
            f"[{item['source']}] {item['text']}" for item in matches
        )

    @staticmethod
    def _best_excerpt(text: str, query_tokens: set[str]) -> str:
        sentences = [
            part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()
        ]
        if not sentences:
            return text[:400].strip()

        best_sentence = max(
            sentences,
            key=lambda sentence: sum(
                1 for token in query_tokens if token in _normalize_tokens(sentence)
            ),
        )
        return best_sentence[:400]
