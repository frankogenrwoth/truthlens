"""Tool and resource contracts for the TruthLens MCP surface.

These pydantic models are the executable half of the interface
specification in `docs/architecture/mcp-interface.md`. The MCP SDK derives
each tool's `inputSchema` and `outputSchema` from them and validates every
result against the output schema before it reaches a client, so the written
spec and the wire format cannot drift apart silently: a change to a model
changes both.

These are *presentation* models, deliberately separate from the domain
models in `src/domain/models.py`. `src/adapters/mcp/tools.py` maps domain
objects into them; nothing in `src/domain` imports this module.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

#: Hard ceiling on the text one MCP call may submit.
#:
#: This is a property of the MCP surface, not of the agent budget: the
#: pipeline's own `MAX_INPUT_CHARS` setting may lower the cap further, but
#: it can never raise it above this value. The cap is a constant so the
#: advertised input schema is stable regardless of how the server is
#: configured.
MCP_MAX_INPUT_CHARS = 20_000

#: Hard ceiling on how many corpus hits one call may ask for.
MCP_MAX_TOP_K = 10

#: Hard ceiling on how many stored investigations one listing may return.
MCP_MAX_LIST_LIMIT = 50

#: Longest evidence excerpt returned per hit, in characters.
MCP_SNIPPET_CHARS = 400


class EvidenceItem(BaseModel):
    """One retrieved excerpt.

    `untrusted` is always true for retrieved content: corpus and web text
    is data returned to the caller, never something the server acts on.
    The flag is carried explicitly so a client can tell evidence apart
    from the server's own statements about it.
    """

    title: str = ""
    source: str = ""
    url: str | None = None
    score: float = 0.0
    snippet: str = ""
    metadata: dict[str, str] = Field(default_factory=dict)
    untrusted: bool = True


class CitationItem(BaseModel):
    """A source cited by a verdict."""

    title: str = ""
    url: str | None = None
    source_type: str = "unknown"
    provenance: str = ""
    metadata: dict[str, str] = Field(default_factory=dict)


class VerdictSummary(BaseModel):
    """The bounded assessment of a whole text or of one sub-claim."""

    category: str | None = None
    confidence: float | None = None
    explanation: str = ""
    citations: list[CitationItem] = Field(default_factory=list)


class ClaimVerdictSummary(BaseModel):
    """One sub-claim's verdict, with the evidence that produced it.

    The evidence is repeated per claim rather than referenced by index into
    the document-level union: a client rendering one claim's verdict should
    not have to filter the union by source to find what supported it.
    """

    claim_id: str = ""
    claim: str = ""
    category: str | None = None
    confidence: float | None = None
    explanation: str = ""
    assessment: str = ""
    stop_reason: str = ""
    iterations: int = 0
    citations: list[CitationItem] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)


class VerificationResult(BaseModel):
    """The outcome of one verification, as returned to an MCP client.

    `persisted` states whether the investigation was written to the
    investigation store. The MCP surface is read-only, so it is false for
    a fresh run; the field is measured rather than assumed, so it stays
    truthful if the wiring ever changes.
    """

    investigation_id: str = ""
    status: str = ""
    mode: str = ""
    persisted: bool = False
    truncated: bool = False
    steps_taken: int = 0
    created_at: datetime | None = None
    completed_at: datetime | None = None
    document_verdict: VerdictSummary | None = None
    claims: list[ClaimVerdictSummary] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class CorpusHit(BaseModel):
    """One corpus chunk returned by `search_corpus`."""

    title: str = ""
    source: str = ""
    url: str | None = None
    score: float = 0.0
    snippet: str = ""
    metadata: dict[str, str] = Field(default_factory=dict)
    untrusted: bool = True


class CorpusSearchResult(BaseModel):
    """The outcome of a corpus search.

    `note` carries the reason when there is nothing to show: an empty hit
    list on its own is indistinguishable from a broken search.
    """

    query: str = ""
    hits: list[CorpusHit] = Field(default_factory=list)
    note: str = ""


class InvestigationSummary(BaseModel):
    """One stored investigation, without its evidence."""

    id: str = ""
    claim: str = ""
    status: str = ""
    mode: str = ""
    category: str | None = None
    steps_taken: int = 0
    created_at: datetime | None = None
    completed_at: datetime | None = None


class InvestigationListResult(BaseModel):
    """A page of stored investigations."""

    investigations: list[InvestigationSummary] = Field(default_factory=list)
    note: str = ""


class SourceSummary(BaseModel):
    """One row of the corpus source register.

    The register is the provenance record for the controlled corpus: which
    document, from which organisation, published when, and what it is
    trusted for.
    """

    source_id: str = ""
    title: str = ""
    source_org: str = ""
    source_url: str = ""
    published: str = ""
    document_type: str = ""
    credibility_tier: str = ""
    corpus_area: str = ""
    rag_role: str = ""
