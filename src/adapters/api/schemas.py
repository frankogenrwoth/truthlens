"""HTTP request/response DTOs for the TruthLens API.

These are *presentation* models, deliberately separate from the domain
models. They define the public JSON contract of the API and are mapped
to/from domain objects by the router when the application layer is
implemented.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class CreateInvestigationRequest(BaseModel):
    """Body for POST /investigations — accepts a factual claim."""

    claim: str = Field(min_length=1, max_length=5000, description="Factual claim to verify")
    mode: str = Field(
        default="grounded",
        description=(
            "Evidence workflow: grounded (corpus+web), ungrounded (web only), "
            "or corpus-only (corpus only)"
        ),
    )

    @field_validator("claim")
    @classmethod
    def claim_has_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("claim must contain at least one non-whitespace character")
        return value


class SourceRefResponse(BaseModel):
    """A citation shown to the client (subset of domain.SourceReference).

    `metadata` carries the source's parsed `[{metadata ... }]` header so the
    response is source-grounded.
    """

    title: str
    url: str | None = None
    source_type: str
    provenance: str = ""
    metadata: dict[str, str] = Field(default_factory=dict)


class VerdictResponse(BaseModel):
    """The bounded, explainable assessment of a claim."""

    category: str | None = None
    confidence: float | None = None
    explanation: str | None = None
    citations: list[SourceRefResponse] = Field(default_factory=list)


class ClaimAnalysisResponse(BaseModel):
    """The model's structured analysis of the submitted claim."""

    claim_summary: str = ""
    entities: list[str] = Field(default_factory=list)
    propositions: list[str] = Field(default_factory=list)


class SubClaimResponse(BaseModel):
    """One atomic assertion extracted from the submitted text."""

    claim_id: str
    text: str
    source_span: str | None = None
    entities: list[str] = Field(default_factory=list)
    search_hints: list[str] = Field(default_factory=list)


class EvidenceDocumentResponse(BaseModel):
    """A retrieved evidence excerpt (corpus chunk or open-web hit)."""

    title: str
    source: str
    url: str | None = None
    text: str = ""
    score: float = 0.0
    metadata: dict[str, str] = Field(default_factory=dict)


class ClaimVerdictResponse(BaseModel):
    """One sub-claim's verdict, with the evidence that produced it.

    `stop_reason` is exposed because a verdict reached on `iteration_budget`
    or `model_error` is weaker than one the model closed itself, and a client
    has no other way to tell them apart from the category alone.
    """

    claim_id: str
    claim: str
    category: str | None = None
    confidence: float | None = None
    explanation: str | None = None
    assessment: str = ""
    stop_reason: str = ""
    iterations: int = 0
    citations: list[SourceRefResponse] = Field(default_factory=list)
    evidence: list[EvidenceDocumentResponse] = Field(default_factory=list)


class InvestigationResponse(BaseModel):
    """The public representation of an investigation.

    Mirrors `domain.Investigation`. Once the domain layer exists, this
    is produced via `InvestigationResponse.from_domain(...)`.
    """

    id: str
    claim: str
    status: str
    mode: str = "grounded"
    steps_taken: int = 0
    verdict: VerdictResponse | None = None
    analysis: ClaimAnalysisResponse | None = None
    sub_claims: list[SubClaimResponse] = Field(default_factory=list)
    claim_verdicts: list[ClaimVerdictResponse] = Field(default_factory=list)
    evidence: list[EvidenceDocumentResponse] = Field(default_factory=list)
    created_at: datetime
    completed_at: datetime | None = None
