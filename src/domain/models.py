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
class TextEvidence:
    """The submitted text, normalized, as the pipeline's evidence substrate.

    The pipeline's input is a *text*, not a single claim, so this is the
    entry-point value `text_evidence` produces. `text` is what downstream
    nodes read; `raw_text` is kept verbatim so a stored investigation can
    be traced back to exactly what was submitted.

    `content_hash` is the sha256 of the normalized text, which gives a
    stable identity for deduplication and idempotent re-runs.
    `truncated` records that `max_input_chars` clipped `text`, so a
    reader never mistakes a clipped document for a whole one.
    """

    text: str
    raw_text: str
    char_count: int = 0
    truncated: bool = False
    content_hash: str = ""


@dataclass(frozen=True)
class Claim:
    """A factual claim submitted for verification."""

    text: str


@dataclass(frozen=True)
class HistoricalCaseMatch:
    """Untrusted contextual lead requiring independent verification.

    Deliberately excludes historical verdicts, evidence and agent payloads.
    The score counts distinct meaningful terms shared with the new claim.
    """

    record_id: str
    claim: Claim
    created_at: datetime
    score: int
    matched_terms: tuple[str, ...]


@dataclass(frozen=True)
class SubClaim:
    """One atomic, independently verifiable assertion extracted from a text.

    A submitted text usually asserts several things at once. `claim_id` is
    assigned by `extract_claims` and stays stable for the rest of the run,
    so a per-claim verdict and its trace always point back at the same
    assertion. `source_span` is the sentence it was lifted from, which is
    what makes the verdict auditable against the original text.
    """

    claim_id: str
    text: str
    source_span: str | None = None
    entities: list[str] = field(default_factory=list)
    search_hints: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ClaimVerdict:
    """The verdict on one sub-claim, with the evidence gathered for it.

    Evidence is held per-claim rather than pooled: each assertion was
    investigated on its own queries, so a document verdict aggregates
    judgments, never a merged pile of hits. `assessment` is the model's
    prose on how the evidence bears on the claim — the *explanation*
    that reaches a reader is composed from this and the claim text, so
    the claim is always restated verbatim and never paraphrased.

    `tool_calls` is the run's trace for this claim, and `stop_reason`
    names the condition that ended its agent loop, so a verdict is
    explainable after the fact.
    """

    sub_claim: SubClaim
    verdict: Verdict
    assessment: str = ""
    evidence: list[EvidenceDocument] = field(default_factory=list)
    tool_calls: list[dict[str, object]] = field(default_factory=list)
    iterations: int = 0
    stop_reason: str = ""

    @property
    def claim_statement(self) -> str:
        """The verbatim assertion this verdict is about."""
        return self.sub_claim.text


@dataclass(frozen=True)
class ClaimAnalysis:
    """Structured model output for a claim: what it asserts and who/what it involves."""

    claim_summary: str = ""
    entities: list[str] = field(default_factory=list)
    propositions: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Investigation:
    """Aggregate root for one text-verification run.

    `verdict` is the document-level assessment and `claim_verdicts` holds
    the per-sub-claim judgments it was aggregated from, in claim order.
    `evidence` is the deduplicated union across those judgments, kept for
    convenience — the authoritative evidence for a claim is the one on its
    own `ClaimVerdict`.
    """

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
    text_evidence: TextEvidence | None = None
    sub_claims: list[SubClaim] = field(default_factory=list)
    claim_verdicts: list[ClaimVerdict] = field(default_factory=list)
    memory_reuse_allowed: bool = False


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
