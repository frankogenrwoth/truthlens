"""Unit tests for the SQLite investigation store (the store_document tool)."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.domain.models import (
    Claim,
    ClaimAnalysis,
    ClaimVerdict,
    EvidenceDocument,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    SourceReference,
    SubClaim,
    TextEvidence,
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


def _multi_claim_investigation(record_id: str = "inv-multi") -> Investigation:
    """A run whose text yielded several claims, each judged on its own."""
    shared = SourceReference(
        title="Uganda Factbook",
        url="https://example.org/factbook",
        source_type="web_search",
        provenance="web_search",
    )
    evidence = EvidenceDocument(
        title="Uganda Factbook",
        source="web_search",
        url="https://example.org/factbook",
        text="Kampala is the capital.",
        score=0.87,
    )
    return Investigation(
        id=record_id,
        claim=Claim(text="A text asserting several things"),
        status=InvestigationStatus.COMPLETED,
        steps_taken=9,
        created_at=NOW,
        completed_at=NOW,
        mode=RetrievalMode.GROUNDED,
        text_evidence=TextEvidence(
            text="Kampala is the capital. The Nile is long.",
            raw_text="Kampala  is the capital.\n\n\nThe Nile is long.",
            char_count=42,
            truncated=False,
            content_hash="abc123",
        ),
        sub_claims=[
            SubClaim(
                claim_id="c1",
                text="Kampala is the capital.",
                source_span="Kampala is the capital.",
                entities=["Kampala"],
                search_hints=["Uganda capital city"],
            ),
            SubClaim(claim_id="c2", text="The Nile is long."),
        ],
        claim_verdicts=[
            ClaimVerdict(
                sub_claim=SubClaim(
                    claim_id="c1",
                    text="Kampala is the capital.",
                    source_span="Kampala is the capital.",
                    entities=["Kampala"],
                    search_hints=["Uganda capital city"],
                ),
                verdict=Verdict(
                    category=VerdictCategory.SUPPORTED,
                    confidence=0.91,
                    explanation="The text claims: ...",
                    citations=[shared],
                ),
                assessment="The factbook names Kampala.",
                evidence=[evidence],
                tool_calls=[{"name": "query_web", "arguments": {"query": "x"}, "ok": True}],
                iterations=2,
                stop_reason="final_answer",
            ),
            ClaimVerdict(
                sub_claim=SubClaim(claim_id="c2", text="The Nile is long."),
                verdict=Verdict(category=VerdictCategory.UNVERIFIED, confidence=None),
                assessment="No source was found.",
                evidence=[],
                tool_calls=[{"name": "query_corpus", "arguments": {}, "ok": False}],
                iterations=3,
                stop_reason="iteration_budget",
            ),
        ],
    )


class MultiClaimPersistenceTest(unittest.TestCase):
    """The per-claim half of the aggregate has to survive a round trip."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SqliteInvestigationStore(Path(self.tmp.name) / "multi.db")
        self.store.open()

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_sub_claims_and_text_round_trip(self) -> None:
        self.store.save(_multi_claim_investigation())
        loaded = self.store.get("inv-multi")
        assert loaded is not None

        assert loaded.text_evidence is not None
        self.assertEqual(loaded.text_evidence.text, "Kampala is the capital. The Nile is long.")
        self.assertEqual(loaded.text_evidence.content_hash, "abc123")
        self.assertFalse(loaded.text_evidence.truncated)

        self.assertEqual([sc.claim_id for sc in loaded.sub_claims], ["c1", "c2"])
        self.assertEqual(loaded.sub_claims[0].search_hints, ["Uganda capital city"])
        self.assertEqual(loaded.sub_claims[1].text, "The Nile is long.")

    def test_claim_verdicts_round_trip_with_their_own_evidence(self) -> None:
        self.store.save(_multi_claim_investigation())
        loaded = self.store.get("inv-multi")
        assert loaded is not None
        self.assertEqual(len(loaded.claim_verdicts), 2)

        first = loaded.claim_verdicts[0]
        self.assertEqual(first.sub_claim.claim_id, "c1")
        self.assertEqual(first.claim_statement, "Kampala is the capital.")
        self.assertIs(first.verdict.category, VerdictCategory.SUPPORTED)
        self.assertAlmostEqual(first.verdict.confidence or 0.0, 0.91)
        self.assertEqual(first.assessment, "The factbook names Kampala.")
        self.assertEqual(len(first.evidence), 1)
        self.assertEqual(first.evidence[0].source, "web_search")
        self.assertEqual(first.iterations, 2)
        self.assertEqual(first.stop_reason, "final_answer")
        self.assertEqual(first.tool_calls[0]["name"], "query_web")

    def test_each_claim_keeps_its_own_evidence_separately(self) -> None:
        # Evidence is per-claim, not pooled: claim 2 gathered nothing.
        self.store.save(_multi_claim_investigation())
        loaded = self.store.get("inv-multi")
        assert loaded is not None
        self.assertEqual(len(loaded.claim_verdicts[0].evidence), 1)
        self.assertEqual(loaded.claim_verdicts[1].evidence, [])

    def test_a_record_without_claims_reads_back_empty_not_broken(self) -> None:
        self.store.save(_investigation())
        loaded = self.store.get("inv-1")
        assert loaded is not None
        self.assertEqual(loaded.sub_claims, [])
        self.assertEqual(loaded.claim_verdicts, [])
        self.assertIsNone(loaded.text_evidence)

    def test_a_corrupt_claim_payload_degrades_to_empty(self) -> None:
        self.store.save(_multi_claim_investigation())
        self.store._raw.execute(  # noqa: SLF001 — exercising the corrupt path
            "UPDATE investigations SET claim_verdicts_json = 'not json'"
        )
        self.store._raw.commit()  # noqa: SLF001
        loaded = self.store.get("inv-multi")
        assert loaded is not None
        self.assertEqual(loaded.claim_verdicts, [])
        self.assertEqual(len(loaded.sub_claims), 2)


class SchemaMigrationTest(unittest.TestCase):
    """A database written before the per-claim columns existed must still work."""

    _OLD_SCHEMA = """
    CREATE TABLE investigations (
        record_id TEXT PRIMARY KEY,
        claim_text TEXT NOT NULL,
        mode TEXT NOT NULL,
        status TEXT NOT NULL,
        steps_taken INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        completed_at TEXT,
        analysis_json TEXT,
        verdict_json TEXT,
        evidence_json TEXT NOT NULL DEFAULT '[]',
        stored_at TEXT NOT NULL
    );
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "legacy.db"
        legacy = sqlite3.connect(self.db_path)
        legacy.executescript(self._OLD_SCHEMA)
        legacy.execute(
            "INSERT INTO investigations (record_id, claim_text, mode, status, "
            "steps_taken, created_at, stored_at) VALUES ('old', 'a legacy claim', "
            "'grounded', 'completed', 4, '2026-01-01T00:00:00', '2026-01-01T00:00:00')"
        )
        legacy.commit()
        legacy.close()
        self.store = SqliteInvestigationStore(self.db_path)

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_open_adds_the_missing_columns(self) -> None:
        self.store.open()
        columns = {
            row["name"] for row in self.store._raw.execute(  # noqa: SLF001
                "PRAGMA table_info(investigations)"
            )
        }
        self.assertIn("sub_claims_json", columns)
        self.assertIn("claim_verdicts_json", columns)
        self.assertIn("text_json", columns)

    def test_a_legacy_row_still_reads_back(self) -> None:
        loaded = self.store.get("old")
        assert loaded is not None
        self.assertEqual(loaded.claim.text, "a legacy claim")
        self.assertEqual(loaded.steps_taken, 4)
        self.assertEqual(loaded.sub_claims, [])
        self.assertEqual(loaded.claim_verdicts, [])
        self.assertIsNone(loaded.text_evidence)

    def test_a_new_save_into_a_legacy_database_works(self) -> None:
        self.store.save(_multi_claim_investigation("inv-new"))
        loaded = self.store.get("inv-new")
        assert loaded is not None
        self.assertEqual(len(loaded.claim_verdicts), 2)

    def test_migration_is_idempotent(self) -> None:
        self.store.open()
        self.store.close()
        self.store.open()
        self.assertEqual(self.store.count(), 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
