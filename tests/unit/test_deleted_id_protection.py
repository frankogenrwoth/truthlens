"""Durable ID-only protection for explicit deletion and retention cleanup."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.domain.models import Claim, Investigation, InvestigationStatus
from src.infrastructure.investigation_store import SqliteInvestigationStore


NOW = datetime(2026, 10, 10, 12, tzinfo=timezone.utc)


def _case(record_id: str = "case-1") -> Investigation:
    return Investigation(
        id=record_id, claim=Claim(text="Sensitive investigation content"),
        status=InvestigationStatus.COMPLETED, steps_taken=1, created_at=NOW,
    )


class DeletedInvestigationIdProtectionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "protection.db"
        self.store = SqliteInvestigationStore(self.db_path)
        self.store.open()

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _protected_ids(self) -> list[str]:
        return [row[0] for row in self.store._raw.execute(
            "SELECT record_id FROM investigation_tombstones ORDER BY record_id"
        )]

    def test_delete_protects_id_and_rejects_stale_or_fresh_objects(self) -> None:
        original = _case()
        self.store.save(original)
        self.store.set_memory_reuse_permission(original.id, allowed=True)
        stale = self.store.get(original.id)
        self.assertTrue(self.store.delete(original.id))
        self.assertEqual(self._protected_ids(), [original.id])
        for candidate in (original, stale, replace(stale, created_at=NOW + timedelta(days=1))):
            with self.subTest(candidate=candidate):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "protected after deletion"):
                    self.store.save(candidate)
                self.assertFalse(self.store._raw.in_transaction)
                self.assertIsNone(self.store.get(original.id))
        self.assertEqual(self.store.list(), [])
        self.assertEqual(self.store.count(), 0)
        self.assertFalse(self.store.set_memory_reuse_permission(original.id, allowed=True))

    def test_protection_is_committed_and_survives_a_new_store_instance(self) -> None:
        self.store.save(_case())
        self.store.delete("case-1")
        with closing(sqlite3.connect(self.db_path)) as reader:
            self.assertEqual(reader.execute(
                "SELECT record_id FROM investigation_tombstones"
            ).fetchall(), [("case-1",)])
        self.store.close()
        with SqliteInvestigationStore(self.db_path) as reopened:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "protected after deletion"):
                reopened.save(_case())
            self.assertIsNone(reopened.get("case-1"))

    def test_repeated_and_unknown_deletion_preserve_return_contract(self) -> None:
        self.store.save(_case())
        self.assertTrue(self.store.delete("case-1"))
        self.assertFalse(self.store.delete("case-1"))
        self.assertFalse(self.store.delete("never-stored"))
        self.assertEqual(self._protected_ids(), ["case-1"])
        self.store.save(_case("never-stored"))
        self.assertIsNotNone(self.store.get("never-stored"))

    def test_other_ids_payloads_and_consent_remain_unchanged(self) -> None:
        self.store.save(_case())
        self.store.save(_case("existing"))
        self.store.set_memory_reuse_permission("existing", allowed=True)
        existing = self.store.get("existing")
        self.store.delete("case-1")
        self.store.save(_case("new"))
        self.assertEqual(self.store.get("existing"), existing)
        self.store.save(replace(existing, created_at=NOW + timedelta(days=1),
                                memory_reuse_allowed=False))
        self.assertEqual(self.store.get("existing"), existing)
        self.assertEqual(self.store.count(), 2)

    def test_tombstones_contain_only_investigation_ids(self) -> None:
        self.store.save(_case())
        self.store.delete("case-1")
        columns = self.store._raw.execute(
            "PRAGMA table_info(investigation_tombstones)"
        ).fetchall()
        self.assertEqual([row["name"] for row in columns], ["record_id"])
        self.assertEqual(tuple(self.store._raw.execute(
            "SELECT * FROM investigation_tombstones"
        ).fetchone()), ("case-1",))

if __name__ == "__main__":
    unittest.main()
