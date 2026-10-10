"""Business logic rules — deterministic, framework-free.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.domain.models import Investigation


INVESTIGATION_RETENTION = timedelta(days=90)


def is_creation_timestamp_provably_expired(
    created_at: datetime, *, now: datetime | None = None
) -> bool:
    """Prove 90-day expiration; ambiguous naive timestamps return false."""
    current = now if now is not None else datetime.now(timezone.utc)
    if current.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if created_at.utcoffset() is None:
        return False
    elapsed = current.astimezone(timezone.utc) - created_at.astimezone(timezone.utc)
    return elapsed >= INVESTIGATION_RETENTION


def is_investigation_expired(
    investigation: Investigation, *, now: datetime | None = None
) -> bool:
    """Check expiration from original creation time, inclusive at 90 days.

    An ambiguous naive creation timestamp is treated as expired for memory
    eligibility. This does not assign it a timezone or authorize deletion.
    An injected clock must be timezone-aware; offsets are normalized to UTC.
    """
    expired = is_creation_timestamp_provably_expired(investigation.created_at, now=now)
    return investigation.created_at.utcoffset() is None or expired


def is_investigation_memory_eligible(
    investigation: Investigation, *, now: datetime | None = None
) -> bool:
    """Require explicit case consent and an unexpired, unambiguous timestamp.

    This is the retention/consent gate, not a relevance or evidence assessment.
    """
    expired = is_investigation_expired(investigation, now=now)
    return investigation.memory_reuse_allowed and not expired
