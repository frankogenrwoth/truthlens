"""Unit tests for the AnalyzeClaimUseCase pipeline (offline, mock embedder/LLM).

The test vector store lives in a temp directory so unit runs never touch the
indexed `embeddings.db` at the repo root.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.config import Settings
from src.container import Container
from src.infrastructure.embedding_client import MockEmbeddingClient
from src.infrastructure.persistence import SqliteEmbeddingStore
from src.infrastructure.vector_corpus import EmbeddingCorpusRetriever

TEST_DIMENSIONS = 128
CHUNK_KAMPALA = "Kampala is the capital city of Uganda."
CHUNK_NILE = "The Albert Nile flows north into South Sudan."


def _settings(tmp_db: Path) -> Settings:
    return Settings(
        llm_provider="mock",
        embedding_provider="mock",
        embedding_dimensions=TEST_DIMENSIONS,
        embedding_db_path=str(tmp_db),
    )


def _seed_store(db_path: Path) -> None:
    """Write two mock-embedded chunks into a fresh store at `db_path`."""
    embedder = MockEmbeddingClient(dimensions=TEST_DIMENSIONS)
    with SqliteEmbeddingStore(db_path) as store:
        store.replace_source(
            source="geography/kampala.md",
            content_hash="h-kampala",
            rows=[
                {
                    "heading_path": "",
                    "chunk_index": 0,
                    "text": CHUNK_KAMPALA,
                    "embedding": embedder.embed(CHUNK_KAMPALA),
                }
            ],
            model=embedder.model,
            dimensions=embedder.dimensions,
            indexed_at="2026-01-01T00:00:00+00:00",
            metadata={
                "title": "Kampala Facts",
                "source_org": "Test Organisation",
                "source_url": "https://example.org/kampala",
                "corpus_area": "geography",
            },
            original_text=CHUNK_KAMPALA,
        )
        store.replace_source(
            source="geography/nile.md",
            content_hash="h-nile",
            rows=[
                {
                    "heading_path": "",
                    "chunk_index": 0,
                    "text": CHUNK_NILE,
                    "embedding": embedder.embed(CHUNK_NILE),
                }
            ],
            model=embedder.model,
            dimensions=embedder.dimensions,
            indexed_at="2026-01-01T00:00:00+00:00",
            metadata={
                "title": "Nile Basin",
                "source_org": "Test Organisation",
                "source_url": "https://example.org/nile",
                "corpus_area": "geography",
            },
            original_text=CHUNK_NILE,
        )
        store.set_meta(model=embedder.model, dimensions=str(embedder.dimensions))


class AnalyzeClaimUseCaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "embeddings.db"
        _seed_store(self.db_path)

        self.container = Container()
        self.container.settings.override(_settings(self.db_path))
        self.service = self.container.service()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_execute_returns_completed_investigation_with_evidence(self) -> None:
        investigation = self.service.execute(CHUNK_KAMPALA)
        self.assertEqual(investigation.status.value, "completed")
        self.assertEqual(investigation.claim.text, CHUNK_KAMPALA)
        self.assertGreaterEqual(investigation.steps_taken, 4)
        self.assertIsNotNone(investigation.analysis)
        self.assertIsNotNone(investigation.verdict)
        self.assertEqual(
            investigation.verdict.citations[0].title, "Kampala Facts"
        )

    def test_execute_with_short_claim(self) -> None:
        investigation = self.service.execute("Uganda is landlocked")
        self.assertEqual(investigation.status.value, "completed")
        self.assertIsNotNone(investigation.verdict)

    def test_execute_grounded_legacy_compatibility(self) -> None:
        investigation = self.service.execute_grounded("Uganda is landlocked", top_k=2)
        self.assertEqual(investigation.status.value, "completed")
        self.assertIsNotNone(investigation.grounded_answer)
        self.assertTrue(investigation.grounded_answer.answer)


class EmbeddingCorpusRetrieverTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "embeddings.db"
        _seed_store(self.db_path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_search_ranks_matching_chunk_first(self) -> None:
        retriever = EmbeddingCorpusRetriever(
            store=SqliteEmbeddingStore(self.db_path),
            embedder=MockEmbeddingClient(dimensions=TEST_DIMENSIONS),
        )
        results = retriever.search(CHUNK_KAMPALA, top_k=2)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "Kampala Facts")
        self.assertGreater(results[0]["score"], results[1]["score"])
        self.assertEqual(results[0]["url"], "https://example.org/kampala")

    def test_search_empty_when_store_missing(self) -> None:
        retriever = EmbeddingCorpusRetriever(
            store=SqliteEmbeddingStore(Path(self.tmp.name) / "missing.db"),
            embedder=MockEmbeddingClient(dimensions=TEST_DIMENSIONS),
        )
        self.assertEqual(retriever.search(CHUNK_KAMPALA), [])

    def test_search_empty_query(self) -> None:
        retriever = EmbeddingCorpusRetriever(
            store=SqliteEmbeddingStore(self.db_path),
            embedder=MockEmbeddingClient(dimensions=TEST_DIMENSIONS),
        )
        self.assertEqual(retriever.search("   "), [])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()