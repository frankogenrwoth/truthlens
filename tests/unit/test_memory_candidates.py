"""Bounded contextual memory retrieval, without relevance or evidence reuse."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src.domain.models import Claim, Investigation, InvestigationStatus
from src.infrastructure.investigation_store import SqliteInvestigationStore


NOW = datetime(2026, 10, 10, 12, tzinfo=timezone.utc)
BOUNDARY = NOW - timedelta(days=90)


def _case(record_id: str = "case-1", *, created_at: datetime = NOW) -> Investigation:
    return Investigation(
        id=record_id, claim=Claim(text="Historical context requiring fresh verification"),
        status=InvestigationStatus.COMPLETED, steps_taken=1, created_at=created_at,
    )


class MemoryCandidateRetrievalTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "candidates.db"
        self.store = SqliteInvestigationStore(self.db_path)
        self.store.open()

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _save_allowed(self, record_id: str, *, created_at: datetime = NOW) -> None:
        self.store.save(_case(record_id, created_at=created_at))
        self.store.set_memory_reuse_permission(record_id, allowed=True)

    def _ids(self, *, now: datetime = NOW) -> list[str]:
        return [case.id for case in self.store.list_memory_candidates(now=now)]

    def test_empty_database_returns_no_candidates(self) -> None:
        self.assertEqual(self._ids(), [])

    def test_explicit_permission_is_required_and_revocation_is_immediate(self) -> None:
        investigation = _case()
        self.store.save(investigation)
        self.assertEqual(self._ids(), [])
        self.store.set_memory_reuse_permission(investigation.id, allowed=True)
        self.assertEqual(self.store.list_memory_candidates(now=NOW), [
            replace(investigation, memory_reuse_allowed=True)
        ])
        self.store.set_memory_reuse_permission(investigation.id, allowed=False)
        self.assertEqual(self._ids(), [])

    def test_expiration_boundary_is_filtered_before_cleanup(self) -> None:
        self._save_allowed("old", created_at=BOUNDARY - timedelta(seconds=1))
        self._save_allowed("exact", created_at=BOUNDARY)
        self._save_allowed("before", created_at=BOUNDARY + timedelta(seconds=1))
        self.assertEqual(self._ids(), ["before"])
        self.assertEqual(self.store.count(), 3)
        self.assertIsNotNone(self.store.get("exact"))

    def test_naive_and_invalid_creation_timestamps_are_excluded(self) -> None:
        self._save_allowed("naive", created_at=NOW.replace(tzinfo=None))
        for index, invalid in enumerate(("", "not a date", b"not a date")):
            record_id = f"invalid-{index}"
            self._save_allowed(record_id)
            self.store._raw.execute(
                "UPDATE investigations SET created_at = ? WHERE record_id = ?",
                (invalid, record_id),
            )
        self.store._raw.commit()
        self.assertEqual(self._ids(), [])
        self.assertEqual(self.store.count(), 4)

    def test_missing_ids_or_invalid_permission_are_excluded(self) -> None:
        for record_id in ("", "   ", "missing-id", "invalid-permission"):
            self._save_allowed(record_id)
        self.store._raw.execute(
            "UPDATE investigations SET record_id = NULL WHERE record_id = 'missing-id'"
        )
        # Model corruption without weakening the production constraint.
        self.store._raw.execute("PRAGMA ignore_check_constraints = ON")
        self.store._raw.execute(
            "UPDATE investigations SET memory_reuse_allowed = 2 "
            "WHERE record_id = 'invalid-permission'"
        )
        self.store._raw.execute("PRAGMA ignore_check_constraints = OFF")
        self.store._raw.commit()
        self.assertEqual(self._ids(), [])

    def test_deleted_and_tombstoned_ids_are_excluded(self) -> None:
        self._save_allowed("deleted")
        self.store.delete("deleted")
        self._save_allowed("protected")
        # Model an inconsistent database: protection takes precedence over a live row.
        self.store._raw.execute(
            "INSERT INTO investigation_tombstones (record_id) VALUES ('protected')"
        )
        self.store._raw.commit()
        self._save_allowed("eligible")
        self.assertEqual(self._ids(), ["eligible"])
        self.assertIsNotNone(self.store.get("protected"))

    def test_five_case_limit_is_applied_after_filtering_and_bounds_hydration(self) -> None:
        for index in range(12):
            self.store.save(_case(f"unconsented-{index}"))
        for index in range(8):
            self._save_allowed(f"eligible-{index}", created_at=NOW - timedelta(days=index+1))
        self._save_allowed("expired", created_at=BOUNDARY)
        self._save_allowed("naive", created_at=NOW.replace(tzinfo=None))
        with patch.object(self.store, "_to_investigation", wraps=self.store._to_investigation) as restore:
            ids = self._ids()
            self.assertEqual(restore.call_count, 5)
        self.assertEqual(ids, [f"eligible-{index}" for index in range(5)])
        self.assertEqual(len(ids), len(set(ids)))

    def test_utc_ordering_and_id_ties_are_stable_after_reopening(self) -> None:
        self._save_allowed("z-tie")
        self._save_allowed("a-tie", created_at=NOW.astimezone(timezone(timedelta(hours=3))))
        self._save_allowed("older", created_at=(NOW - timedelta(seconds=1)).astimezone(
            timezone(timedelta(hours=5)))
        )
        self._save_allowed("newest", created_at=NOW + timedelta(microseconds=1))
        expected = ["newest", "a-tie", "z-tie", "older"]
        self.assertEqual(self._ids(), expected)
        self.assertEqual(self._ids(), expected)
        self.store.close()
        self.store.open()
        self.assertEqual(self._ids(), expected)

    def test_retrieval_preserves_all_rows_permissions_and_tombstones(self) -> None:
        self._save_allowed("allowed")
        self._save_allowed("expired", created_at=BOUNDARY)
        self._save_allowed("deleted")
        self.store.delete("deleted")
        def snapshot() -> tuple:
            return (
                [tuple(row) for row in self.store._raw.execute(
                    "SELECT * FROM investigations ORDER BY record_id")],
                [tuple(row) for row in self.store._raw.execute(
                    "SELECT * FROM investigation_tombstones ORDER BY record_id")],
            )
        before = snapshot()
        self.assertEqual(self._ids(), ["allowed"])
        self.assertEqual(snapshot(), before)
        self.assertFalse(self.store._raw.in_transaction)

    def test_default_clock_is_utc_and_naive_injected_time_is_rejected(self) -> None:
        self._save_allowed("allowed")
        with patch("src.infrastructure.investigation_store.datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            self.assertEqual([case.id for case in self.store.list_memory_candidates()], ["allowed"])
            clock.now.assert_called_once_with(timezone.utc)
        with self.assertRaisesRegex(ValueError, "now must be timezone-aware"):
            self.store.list_memory_candidates(now=NOW.replace(tzinfo=None))


if __name__ == "__main__":
    unittest.main()
