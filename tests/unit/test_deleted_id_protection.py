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

    def test_tombstone_failure_rolls_back_individual_deletion(self) -> None:
        original = _case()
        self.store.save(original)
        self.store._raw.execute(
            "CREATE TRIGGER refuse_protection BEFORE INSERT ON investigation_tombstones "
            "BEGIN SELECT RAISE(ABORT, 'protection failure'); END"
        )
        self.store._raw.commit()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "protection failure"):
            self.store.delete(original.id)
        self.assertEqual(self.store.get(original.id), original)
        self.assertEqual(self._protected_ids(), [])
        self.assertFalse(self.store._raw.in_transaction)

    def test_failed_deletion_does_not_protect_a_live_id(self) -> None:
        self.store.save(_case())
        self.store._raw.execute(
            "CREATE TRIGGER refuse_delete BEFORE DELETE ON investigations "
            "BEGIN SELECT RAISE(ABORT, 'delete failure'); END"
        )
        self.store._raw.commit()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "delete failure"):
            self.store.delete("case-1")
        self.assertEqual(self._protected_ids(), [])
        self.store.save(replace(_case(), claim=Claim(text="Updated live case")))
        self.assertEqual(self.store.get("case-1").claim.text, "Updated live case")

    def test_expiration_cleanup_protects_ids_against_fresh_timestamp_recreation(self) -> None:
        expired = replace(_case(), created_at=NOW - timedelta(days=90))
        self.store.save(expired)
        self.assertEqual(self.store.cleanup_expired(now=NOW), 1)
        self.store.close()
        self.store.open()
        self.assertEqual(self._protected_ids(), [expired.id])
        for candidate in (expired, replace(expired, created_at=NOW)):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "protected after deletion"):
                self.store.save(candidate)
        self.assertEqual(self.store.cleanup_expired(now=NOW), 0)

    def test_cleanup_protection_failure_rolls_back_the_whole_batch(self) -> None:
        for record_id in ("first", "second"):
            self.store.save(replace(_case(record_id), created_at=NOW - timedelta(days=90)))
        before = self.store.list()
        self.store._raw.execute(
            "CREATE TRIGGER refuse_second_protection BEFORE INSERT ON investigation_tombstones "
            "WHEN NEW.record_id = 'second' "
            "BEGIN SELECT RAISE(ABORT, 'protection failure'); END"
        )
        self.store._raw.commit()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "protection failure"):
            self.store.cleanup_expired(now=NOW)
        self.assertEqual(self.store.list(), before)
        self.assertEqual(self._protected_ids(), [])
        self.assertFalse(self.store._raw.in_transaction)

    def test_ambiguous_legacy_case_is_retained_until_explicitly_deleted(self) -> None:
        legacy = replace(_case(), created_at=datetime(1970, 1, 1))
        self.store.save(legacy)
        self.assertEqual(self.store.cleanup_expired(now=NOW), 0)
        self.assertEqual(self._protected_ids(), [])
        self.store.save(replace(legacy, created_at=NOW))
        self.assertEqual(self.store.get(legacy.id).created_at, legacy.created_at)
        self.assertTrue(self.store.delete(legacy.id))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "protected after deletion"):
            self.store.save(legacy)


if __name__ == "__main__":
    unittest.main()
