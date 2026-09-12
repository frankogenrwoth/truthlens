"""Pure domain models — no framework imports."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime


class InvestigationStatus(str, enum.Enum):
    """Lifecycle of an investigation in the system."""

    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class Claim:
    """A factual claim submitted for verification."""

    text: str


@dataclass(frozen=True)
class ClaimAnalysis:
    """Structured model output for a claim: what it asserts and who/what it involves."""

    claim_summary: str = ""
    entities: list[str] = field(default_factory=list)
    propositions: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Investigation:
    """Aggregate root for a single claim-verification run."""

    id: str
    claim: Claim
    status: InvestigationStatus
    steps_taken: int
    created_at: datetime
    completed_at: datetime | None = None
    analysis: ClaimAnalysis | None = None