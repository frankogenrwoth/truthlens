"""Unit tests for the AnalyzeClaimUseCase pipeline (offline, mock embedder/LLM).

The test vector store lives in a temp directory so unit runs never touch the
indexed `embeddings.db` at the repo root.

The LLM is overridden with a scripted one rather than the container's plain
mock. That is deliberate: the container's mock is a *dumb* stub with no
declared replies, so it extracts no claims and every run degrades to
"unverified". A test that wants the pipeline to actually do work has to say
what the model says — see `_scripted_llm`.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.application.agent import ModelTurn, ToolCall
from src.config import Settings
from src.container import Container
from src.infrastructure.embedding_client import MockEmbeddingClient
from src.infrastructure.llm_client import MockLLMClient
from src.infrastructure.persistence import SqliteEmbeddingStore
from src.infrastructure.prompt_loader import PromptLoader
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


def _scripted_llm(claim_text: str) -> MockLLMClient:
    """A model that splits `claim_text` into one claim, then checks it.

    The trajectory is one corpus search followed by a verdict — the
    shortest run that still exercises retrieval end to end against the
    seeded vector store.
    """
    return MockLLMClient(
        model="mock",
        prompts=PromptLoader(),
        structured={
            "claim_extractor": {
                "claims": [{"text": claim_text, "source_span": claim_text}]
            },
            "verdict_combiner": {"summary": "The text is accurate."},
        },
        script=[
            ModelTurn(
                tool_calls=[
                    ToolCall(
                        id="c1", name="query_corpus", arguments={"query": claim_text}
                    )
                ]
            ),
            ModelTurn(
                content=(
                    '{"category": "supported", "confidence": 0.85,'
                    ' "assessment": "The corpus names Kampala as the capital."}'
                )
            ),
        ],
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
        self.container.llm.override(_scripted_llm(CHUNK_KAMPALA))
        self.service = self.container.service()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_execute_returns_completed_investigation_with_evidence(self) -> None:
        investigation = self.service.execute(CHUNK_KAMPALA)
        self.assertEqual(investigation.status.value, "completed")
        self.assertEqual(investigation.claim.text, CHUNK_KAMPALA)
        self.assertEqual(investigation.mode.value, "grounded")
        # text_evidence + extract_claims + one analyze_claim per claim +
        # combine_verdicts. `save_verdict` is a persistence side effect and
        # is not counted as a step of the investigation.
        self.assertEqual(investigation.steps_taken, 4)
        self.assertIsNotNone(investigation.verdict)
        self.assertTrue(investigation.evidence)
        self.assertEqual(
            investigation.verdict.citations[0].title, "Kampala Facts"
        )

    def test_the_run_reports_a_per_claim_verdict(self) -> None:
        # The text was split into one claim, and that claim carries its
        # own verdict, its own evidence and the reason its loop stopped.
        investigation = self.service.execute(CHUNK_KAMPALA)
        self.assertEqual(len(investigation.claim_verdicts), 1)
        claim_verdict = investigation.claim_verdicts[0]
        self.assertEqual(claim_verdict.claim_statement, CHUNK_KAMPALA)
        self.assertEqual(claim_verdict.verdict.category.value, "supported")
        self.assertTrue(claim_verdict.evidence)
        self.assertEqual(claim_verdict.stop_reason, "final_answer")

    def test_the_summary_names_the_overall_verdict(self) -> None:
        investigation = self.service.execute(CHUNK_KAMPALA)
        assert investigation.verdict is not None
        self.assertIn("The text is accurate.", investigation.verdict.explanation)
        self.assertIn(CHUNK_KAMPALA, investigation.verdict.explanation)

    def test_the_submitted_text_is_recorded_and_normalised(self) -> None:
        investigation = self.service.execute(CHUNK_KAMPALA)
        text_evidence = investigation.text_evidence
        assert text_evidence is not None
        self.assertEqual(text_evidence.text, CHUNK_KAMPALA)
        self.assertFalse(text_evidence.truncated)
        self.assertTrue(text_evidence.content_hash)

    def test_execute_with_short_claim(self) -> None:
        investigation = self.service.execute("Uganda is landlocked")
        self.assertEqual(investigation.status.value, "completed")
        self.assertIsNotNone(investigation.verdict)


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