"""Explicit expiration cleanup using isolated SQLite databases."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src.domain.models import Claim, Investigation, InvestigationStatus
from src.infrastructure.investigation_store import SqliteInvestigationStore


NOW = datetime(2026, 10, 10, 12, tzinfo=timezone.utc)
BOUNDARY = NOW - timedelta(days=90)


def _case(record_id: str, created_at: datetime, *, allowed: bool = False) -> Investigation:
    return Investigation(
        id=record_id, claim=Claim(text="A stored investigation"),
        status=InvestigationStatus.COMPLETED, steps_taken=1,
        created_at=created_at, memory_reuse_allowed=allowed,
    )


class ExpiredInvestigationCleanupTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "cleanup.db"
        self.store = SqliteInvestigationStore(self.db_path)
        self.store.open()

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _snapshot(self) -> dict:
        return {
            row["record_id"]: dict(row)
            for row in self.store._raw.execute("SELECT * FROM investigations")
        }

    def test_cleanup_removes_only_expired_cases_regardless_of_consent(self) -> None:
        cases = [
            _case("older", BOUNDARY - timedelta(seconds=1)),
            _case("exact", BOUNDARY, allowed=True),
            _case("before-expiration", BOUNDARY + timedelta(seconds=1), allowed=True),
            _case("new", NOW),
        ]
        for case in cases:
            self.store.save(case)
        before = self._snapshot()
        self.assertEqual(self.store.cleanup_expired(now=NOW), 2)
        self.assertIsNone(self.store.get("older"))
        self.assertIsNone(self.store.get("exact"))
        self.assertEqual(self.store.count(), 2)
        self.assertEqual(
            [case.id for case in self.store.list()], ["new", "before-expiration"]
        )
        self.assertEqual(self._snapshot(), {
            key: value for key, value in before.items()
            if key in ("new", "before-expiration")
        })
        self.assertIs(self.store.get("before-expiration").memory_reuse_allowed, True)
        self.assertIs(self.store.get("new").memory_reuse_allowed, False)

    def test_naive_and_invalid_creation_timestamps_are_retained(self) -> None:
        self.store.save(_case("naive", datetime(1970, 1, 1), allowed=True))
        self.store.save(_case("invalid", BOUNDARY))
        self.store._raw.execute(
            "UPDATE investigations SET created_at = 'not a timestamp' "
            "WHERE record_id = 'invalid'"
        )
        self.store._raw.commit()
        before = self._snapshot()
        self.assertEqual(self.store.cleanup_expired(now=NOW), 0)
        self.assertEqual(self._snapshot(), before)

    def test_offset_timestamps_use_utc_instants(self) -> None:
        offset = timezone(timedelta(hours=3))
        self.store.save(_case("expired", BOUNDARY.astimezone(offset)))
        self.store.save(_case(
            "retained", (BOUNDARY + timedelta(seconds=1)).astimezone(offset)
        ))
        now = NOW.astimezone(timezone(timedelta(hours=-5)))
        self.assertEqual(self.store.cleanup_expired(now=now), 1)
        self.assertIsNone(self.store.get("expired"))
        self.assertIsNotNone(self.store.get("retained"))

    def test_no_expired_records_and_empty_database_are_safe(self) -> None:
        self.assertEqual(self.store.cleanup_expired(now=NOW), 0)
        self.store.save(_case("new", NOW))
        before = self._snapshot()
        self.assertEqual(self.store.cleanup_expired(now=NOW), 0)
        self.assertEqual(self._snapshot(), before)

    def test_cleanup_is_committed_idempotent_and_survives_reopening(self) -> None:
        self.store.save(_case("expired", BOUNDARY))
        self.store.save(_case("new", NOW, allowed=True))
        self.assertEqual(self.store.cleanup_expired(now=NOW), 1)
        with closing(sqlite3.connect(self.db_path)) as reader:
            self.assertEqual(reader.execute(
                "SELECT record_id FROM investigations"
            ).fetchall(), [("new",)])
        self.assertEqual(self.store.cleanup_expired(now=NOW), 0)
        self.store.close()
        self.store.open()
        self.assertIsNone(self.store.get("expired"))
        self.assertEqual(self.store.count(), 1)
        self.assertIs(self.store.get("new").memory_reuse_allowed, True)
        self.assertEqual(self.store.cleanup_expired(now=NOW), 0)

    def test_resave_and_permission_update_cannot_extend_existing_retention(self) -> None:
        expired = _case("expired", BOUNDARY)
        self.store.save(expired)
        self.store.save(replace(expired, created_at=NOW, completed_at=NOW))
        self.store.set_memory_reuse_permission(expired.id, allowed=True)
        self.assertEqual(self.store.get(expired.id).created_at, BOUNDARY)
        self.assertEqual(self.store.cleanup_expired(now=NOW), 1)

    def test_cleanup_rolls_back_all_deletions_if_one_fails(self) -> None:
        self.store.save(_case("first", BOUNDARY))
        self.store.save(_case("second", BOUNDARY))
        before = self._snapshot()
        self.store._raw.execute(
            "CREATE TRIGGER refuse_second BEFORE DELETE ON investigations "
            "WHEN OLD.record_id = 'second' "
            "BEGIN SELECT RAISE(ABORT, 'cleanup failure'); END"
        )
        self.store._raw.commit()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "cleanup failure"):
            self.store.cleanup_expired(now=NOW)
        self.assertFalse(self.store._raw.in_transaction)
        self.assertEqual(self._snapshot(), before)
        self.store._raw.execute("DROP TRIGGER refuse_second")
        self.store._raw.commit()
        self.assertEqual(self.store.cleanup_expired(now=NOW), 2)

    def test_cleanup_ignores_unrelated_tables_and_corrupt_payloads(self) -> None:
        self.store.save(_case("expired", BOUNDARY))
        self.store._raw.execute("CREATE TABLE unrelated (value TEXT)")
        self.store._raw.execute("INSERT INTO unrelated VALUES ('preserve')")
        self.store._raw.execute(
            "UPDATE investigations SET verdict_json = 'not JSON'"
        )
        self.store._raw.commit()
        self.assertEqual(self.store.cleanup_expired(now=NOW), 1)
        self.assertEqual(self.store._raw.execute(
            "SELECT value FROM unrelated"
        ).fetchone()[0], "preserve")

    def test_naive_current_time_is_rejected_without_deletion(self) -> None:
        self.store.save(_case("expired", BOUNDARY))
        before = self._snapshot()
        with self.assertRaisesRegex(ValueError, "now must be timezone-aware"):
            self.store.cleanup_expired(now=NOW.replace(tzinfo=None))
        self.assertEqual(self._snapshot(), before)

    def test_default_clock_uses_utc_and_cleanup_is_never_automatic(self) -> None:
        self.store.save(_case("expired", BOUNDARY))
        self.store.close()
        self.store.open()
        self.assertEqual(self.store.count(), 1)
        self.assertIsNotNone(self.store.get("expired"))
        self.assertEqual(len(self.store.list()), 1)
        with patch("src.infrastructure.investigation_store.datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            self.assertEqual(self.store.cleanup_expired(), 1)
            clock.now.assert_called_once_with(timezone.utc)


if __name__ == "__main__":
    unittest.main()
