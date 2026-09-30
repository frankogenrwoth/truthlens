"""Unit tests for the SQLite investigation store (the store_document tool)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.domain.models import (
    Claim,
    ClaimAnalysis,
    EvidenceDocument,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    SourceReference,
    Verdict,
    VerdictCategory,
)
from src.infrastructure.investigation_store import SqliteInvestigationStore

NOW = datetime(2026, 9, 30, 10, 0, 0, tzinfo=timezone.utc)


def _investigation(record_id: str = "inv-1") -> Investigation:
    return Investigation(
        id=record_id,
        claim=Claim(text="Kampala is the capital of Uganda"),
        status=InvestigationStatus.COMPLETED,
        steps_taken=6,
        created_at=NOW,
        completed_at=NOW,
        mode=RetrievalMode.GROUNDED,
        analysis=ClaimAnalysis(
            claim_summary="Capital city claim",
            entities=["Kampala", "Uganda"],
            propositions=["Kampala is Uganda's capital"],
        ),
        verdict=Verdict(
            category=VerdictCategory.SUPPORTED,
            confidence=0.91,
            explanation="Multiple sources agree.",
            citations=[
                SourceReference(
                    title="Uganda Factbook",
                    url="https://example.org/factbook",
                    source_type="web_search",
                    provenance="web_search",
                    metadata={"source_id": "TL-1"},
                )
            ],
        ),
        evidence=[
            EvidenceDocument(
                title="Uganda Factbook",
                source="web_search",
                url="https://example.org/factbook",
                text="Kampala is the capital.",
                score=0.87,
                metadata={"source_type": "web_search"},
            )
        ],
    )


class SqliteInvestigationStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "nested" / "truthlens.db"
        self.store = SqliteInvestigationStore(self.db_path)
        self.store.open()

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_open_creates_the_database_and_parent_dir(self) -> None:
        self.assertTrue(self.db_path.exists())
        self.assertEqual(self.store.count(), 0)

    def test_save_returns_the_record_id_and_persists(self) -> None:
        record_id = self.store.save(_investigation())
        self.assertEqual(record_id, "inv-1")
        self.assertEqual(self.store.count(), 1)

    def test_round_trips_the_full_investigation(self) -> None:
        self.store.save(_investigation())
        loaded = self.store.get("inv-1")

        self.assertIsNotNone(loaded)
        assert loaded is not None  # narrowing for the type checker
        self.assertEqual(loaded.id, "inv-1")
        self.assertEqual(loaded.claim.text, "Kampala is the capital of Uganda")
        self.assertIs(loaded.status, InvestigationStatus.COMPLETED)
        self.assertIs(loaded.mode, RetrievalMode.GROUNDED)
        self.assertEqual(loaded.steps_taken, 6)
        self.assertEqual(loaded.created_at, NOW)
        self.assertEqual(loaded.completed_at, NOW)

        assert loaded.analysis is not None
        self.assertEqual(loaded.analysis.claim_summary, "Capital city claim")
        self.assertEqual(loaded.analysis.entities, ["Kampala", "Uganda"])

        assert loaded.verdict is not None
        self.assertIs(loaded.verdict.category, VerdictCategory.SUPPORTED)
        self.assertAlmostEqual(loaded.verdict.confidence or 0.0, 0.91)
        self.assertEqual(loaded.verdict.explanation, "Multiple sources agree.")
        self.assertEqual(len(loaded.verdict.citations), 1)
        self.assertEqual(loaded.verdict.citations[0].url, "https://example.org/factbook")

        self.assertEqual(len(loaded.evidence), 1)
        self.assertEqual(loaded.evidence[0].source, "web_search")
        self.assertAlmostEqual(loaded.evidence[0].score, 0.87)

    def test_get_unknown_id_returns_none(self) -> None:
        self.assertIsNone(self.store.get("nope"))

    def test_resaving_the_same_id_upserts_instead_of_duplicating(self) -> None:
        self.store.save(_investigation())
        updated = Investigation(
            id="inv-1",
            claim=Claim(text="Updated claim"),
            status=InvestigationStatus.COMPLETED,
            steps_taken=9,
            created_at=NOW,
            completed_at=NOW,
            mode=RetrievalMode.CORPUS_ONLY,
        )
        self.store.save(updated)

        self.assertEqual(self.store.count(), 1)
        loaded = self.store.get("inv-1")
        assert loaded is not None
        self.assertEqual(loaded.claim.text, "Updated claim")
        self.assertEqual(loaded.steps_taken, 9)
        self.assertIs(loaded.mode, RetrievalMode.CORPUS_ONLY)

    def test_list_returns_newest_first_and_respects_limit(self) -> None:
        for index in range(3):
            self.store.save(_investigation(f"inv-{index}"))

        listed = self.store.list()
        self.assertEqual([item.id for item in listed], ["inv-2", "inv-1", "inv-0"])
        self.assertEqual(len(self.store.list(limit=2)), 2)

    def test_partial_investigation_round_trips(self) -> None:
        bare = Investigation(
            id="bare",
            claim=Claim(text="Unverified claim"),
            status=InvestigationStatus.FAILED,
            steps_taken=1,
            created_at=NOW,
        )
        self.store.save(bare)
        loaded = self.store.get("bare")

        assert loaded is not None
        self.assertIsNone(loaded.analysis)
        self.assertIsNone(loaded.verdict)
        self.assertIsNone(loaded.completed_at)
        self.assertEqual(loaded.evidence, [])

    def test_data_survives_reopening_the_database(self) -> None:
        self.store.save(_investigation())
        self.store.close()
        self.store.open()
        self.assertEqual(self.store.count(), 1)

    def test_open_is_optional_the_store_opens_itself_on_first_use(self) -> None:
        """A container singleton is never explicitly opened, so it must self-open."""
        lazy = SqliteInvestigationStore(Path(self.tmp.name) / "lazy" / "tl.db")
        record_id = lazy.save(_investigation())
        self.assertEqual(lazy.count(), 1)
        self.assertIsNotNone(lazy.get(record_id))
        lazy.close()

    def test_reopening_after_close_works(self) -> None:
        self.store.save(_investigation())
        self.store.close()
        self.store.save(_investigation("inv-2"))
        self.assertEqual(self.store.count(), 2)

    def test_close_is_idempotent(self) -> None:
        self.store.close()
        self.store.close()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
