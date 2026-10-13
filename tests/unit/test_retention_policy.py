"""Deterministic retention and case reuse eligibility checks."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src.domain.models import Claim, Investigation, InvestigationStatus
from src.domain.policies import (
    is_creation_timestamp_provably_expired,
    is_investigation_expired,
    is_investigation_memory_eligible,
)
from src.infrastructure.investigation_store import SqliteInvestigationStore


CREATED = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
EXPIRES = CREATED + timedelta(days=90)


def _investigation(*, allowed: bool = False) -> Investigation:
    return Investigation(
        id="case-1",
        claim=Claim(text="A claim requiring independent verification"),
        status=InvestigationStatus.COMPLETED,
        steps_taken=1,
        created_at=CREATED,
        memory_reuse_allowed=allowed,
    )


class InvestigationRetentionPolicyTest(unittest.TestCase):
    def test_provable_expiration_requires_an_aware_creation_timestamp(self) -> None:
        self.assertTrue(is_creation_timestamp_provably_expired(CREATED, now=EXPIRES))
        self.assertFalse(is_creation_timestamp_provably_expired(
            CREATED, now=EXPIRES - timedelta(seconds=1)
        ))
        self.assertFalse(is_creation_timestamp_provably_expired(
            CREATED.replace(tzinfo=None), now=EXPIRES
        ))

    def test_new_investigation_is_not_expired(self) -> None:
        self.assertFalse(is_investigation_expired(_investigation(), now=CREATED))

    def test_one_second_before_expiration_is_not_expired(self) -> None:
        self.assertFalse(is_investigation_expired(
            _investigation(), now=EXPIRES - timedelta(seconds=1)
        ))

    def test_exactly_ninety_days_is_expired(self) -> None:
        self.assertTrue(is_investigation_expired(_investigation(), now=EXPIRES))

    def test_older_than_ninety_days_is_expired(self) -> None:
        self.assertTrue(is_investigation_expired(
            _investigation(), now=EXPIRES + timedelta(seconds=1)
        ))

    def test_offsets_are_compared_as_utc_instants(self) -> None:
        investigation = replace(
            _investigation(),
            created_at=CREATED.astimezone(timezone(timedelta(hours=3))),
        )
        for delta, expired in ((-1, False), (0, True), (1, True)):
            with self.subTest(delta=delta):
                now = (EXPIRES + timedelta(seconds=delta)).astimezone(
                    timezone(timedelta(hours=-5))
                )
                self.assertIs(is_investigation_expired(investigation, now=now), expired)

    def test_naive_legacy_creation_is_ineligible_without_timezone_assumption(self) -> None:
        investigation = replace(_investigation(allowed=True), created_at=CREATED.replace(tzinfo=None))
        before = asdict(investigation)
        self.assertTrue(is_investigation_expired(investigation, now=CREATED))
        self.assertFalse(is_investigation_memory_eligible(investigation, now=CREATED))
        self.assertEqual(asdict(investigation), before)
        self.assertIsNone(investigation.created_at.tzinfo)

    def test_injected_naive_clock_is_rejected(self) -> None:
        for check in (is_investigation_expired, is_investigation_memory_eligible):
            with self.subTest(check=check.__name__):
                with self.assertRaisesRegex(ValueError, "now must be timezone-aware"):
                    check(_investigation(), now=CREATED.replace(tzinfo=None))
        with self.assertRaisesRegex(ValueError, "now must be timezone-aware"):
            is_creation_timestamp_provably_expired(
                CREATED, now=CREATED.replace(tzinfo=None)
            )

    def test_default_clock_uses_aware_utc(self) -> None:
        with patch("src.domain.policies.datetime", wraps=datetime) as clock:
            clock.now.return_value = EXPIRES
            self.assertTrue(is_investigation_expired(_investigation()))
            clock.now.assert_called_once_with(timezone.utc)

    def test_consent_is_required_for_unexpired_memory(self) -> None:
        self.assertFalse(is_investigation_memory_eligible(_investigation(), now=CREATED))
        self.assertTrue(is_investigation_memory_eligible(_investigation(allowed=True), now=CREATED))

    def test_consent_never_overrides_expiration(self) -> None:
        for allowed in (False, True):
            with self.subTest(allowed=allowed):
                investigation = _investigation(allowed=allowed)
                self.assertTrue(is_investigation_expired(investigation, now=EXPIRES))
                self.assertFalse(is_investigation_memory_eligible(investigation, now=EXPIRES))

    def test_checks_leave_domain_and_persisted_records_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with SqliteInvestigationStore(Path(tmp) / "retention.db") as store:
                store.save(_investigation())
                store.set_memory_reuse_permission("case-1", allowed=True)
                loaded = store.get("case-1")
                before = dict(store._raw.execute("SELECT * FROM investigations").fetchone())
                domain_before = asdict(loaded)
                self.assertTrue(is_investigation_expired(loaded, now=EXPIRES))
                self.assertFalse(is_investigation_memory_eligible(loaded, now=EXPIRES))
                self.assertEqual(asdict(loaded), domain_before)
                after = dict(store._raw.execute("SELECT * FROM investigations").fetchone())
                self.assertEqual(after, before)
                # Eligibility checking neither filters nor physically deletes history.
                self.assertEqual(store.get("case-1"), loaded)
                self.assertEqual(store.list(), [loaded])
                self.assertEqual(store.count(), 1)


if __name__ == "__main__":
    unittest.main()
