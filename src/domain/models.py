"""Pure domain models — no framework imports."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime


class InvestigationStatus(str, enum.Enum):
    """Lifecycle of an investigation in the system."""

    COMPLETED = "completed"
    FAILED = "failed"


class RetrievalMode(str, enum.Enum):
    """Where the agent is allowed to retrieve grounding evidence from.

    The mode is the authorization policy for retrieval tools — it does not
    describe verdict quality. Permissions are derived via `ToolPermissions`.
    """

    GROUNDED = "grounded"  # corpus + web
    UNGROUNDED = "ungrounded"  # web only
    CORPUS_ONLY = "corpus-only"  # corpus only


class VerdictCategory(str, enum.Enum):
    """Bounded, evidence-based assessment of a claim."""

    SUPPORTED = "supported"
    REFUTED = "refuted"
    MIXED = "mixed"
    OUTDATED = "outdated"
    UNVERIFIED = "unverified"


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
    mode: RetrievalMode = RetrievalMode.GROUNDED
    analysis: ClaimAnalysis | None = None
    verdict: Verdict | None = None
    evidence: list[EvidenceDocument] = field(default_factory=list)


@dataclass(frozen=True)
class CorpusDocument:
    """A markdown corpus source discovered for indexing.

    `text` is the body with the `[{metadata ... }]` header stripped (what gets
    chunked and embedded). `metadata` is the parsed header and `original_text`
    the raw file content, both persisted so embeddings trace back to their
    source.
    """

    relative_path: str
    text: str
    metadata: dict[str, str] = field(default_factory=dict)
    original_text: str = ""


@dataclass(frozen=True)
class IndexJobResult:
    """Summary of a single corpus indexing run."""

    embedded_sources: int
    skipped_sources: int
    inserted_chunks: int
    pruned_sources: int
    total_chunks: int


# this is the contract for the document search tool
@dataclass(frozen=True)
class EvidenceDocument:
    """A retrieved document excerpt used to assess a claim."""

    title: str
    source: str
    url: str | None = None
    text: str = ""
    score: float = 0.0
    metadata: dict[str, str] = field(default_factory=dict)


# contract for the open web search tool
@dataclass(frozen=True)
class WebSearchResult:
    """A returned web search result (typically from Tavily)."""

    title: str
    url: str
    content: str = ""
    score: float = 0.0
    published_date: str | None = None
    favicon: str | None = None
    result_id: str | None = None


@dataclass(frozen=True)
class WebSearchResponse:
    """Full Tavily-style search payload used by the live web-search node."""

    query: str
    answer: str | None = None
    results: list[WebSearchResult] = field(default_factory=list)
    response_time: float | None = None
    request_id: str | None = None


@dataclass(frozen=True)
class SourceReference:
    """A citation shown to the client for a piece of evidence.

    `metadata` carries the source's parsed `[{metadata ... }]` header (source
    id, title, org, URL, tier, area, role) so output is source-grounded.
    """

    title: str
    url: str | None = None
    source_type: str = "unknown"
    provenance: str = ""
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Verdict:
    """The bounded, explainable assessment of a claim."""

    category: VerdictCategory = VerdictCategory.UNVERIFIED
    confidence: float | None = None
    explanation: str = ""
    citations: list[SourceReference] = field(default_factory=list)
