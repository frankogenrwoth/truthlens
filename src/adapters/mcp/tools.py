"""The read-only capabilities TruthLens exposes over MCP.

`McpToolset` holds the four capabilities — verify a claim, search the
controlled corpus, read a stored investigation, list stored investigations
— and maps the domain objects they return into the presentation models in
`src/adapters/mcp/schemas.py`.

Two rules shape everything here.

**Nothing in this module writes.** The workflow it is given is wired
without an investigation store, so the pipeline's `save_verdict` node is
not part of the graph it runs: the MCP surface cannot persist an
investigation, cannot grant or revoke memory-reuse consent, and cannot
delete or expire a case. Those operations exist on the store, but they are
deliberately not reachable from here.

**Retrieved content is data.** Corpus and web excerpts are returned to the
caller marked `untrusted`; they are never interpreted as instructions, and
they are the only thing the server treats as external input.

Every failure a caller can provoke is raised as `McpToolError` with a
message written for the person reading it. The MCP SDK turns an exception
raised inside a tool into a `isError` result rather than a protocol error,
so the message is the whole of what the client learns.
"""

from __future__ import annotations

from typing import Any, Sequence

from src.adapters.mcp.schemas import (
    MCP_MAX_INPUT_CHARS,
    MCP_MAX_LIST_LIMIT,
    MCP_MAX_TOP_K,
    MCP_SNIPPET_CHARS,
    ClaimVerdictSummary,
    CitationItem,
    CorpusHit,
    CorpusSearchResult,
    EvidenceItem,
    InvestigationListResult,
    InvestigationSummary,
    SourceSummary,
    VerificationResult,
    VerdictSummary,
)
from src.application.interfaces import ClaimAnalysisWorkflow, CorpusPort, InvestigationStore
from src.domain.models import (
    ClaimVerdict,
    EvidenceDocument,
    Investigation,
    RetrievalMode,
    SourceReference,
    Verdict,
)

#: The modes an MCP client may ask for unless the operator widens the list.
DEFAULT_ALLOWED_MODES: tuple[RetrievalMode, ...] = (RetrievalMode.CORPUS_ONLY,)


def parse_allowed_modes(values: Sequence[str]) -> tuple[RetrievalMode, ...]:
    """Parse a configured mode allow-list into retrieval modes.

    An unknown name is an error rather than something to drop: a typo in
    `MCP_ALLOWED_MODES` would otherwise silently change what the surface
    permits, and the operator would not find out until a client was
    refused.
    """
    modes: list[RetrievalMode] = []
    for value in values:
        try:
            modes.append(RetrievalMode(str(value).strip().lower()))
        except ValueError as exc:
            accepted = ", ".join(item.value for item in RetrievalMode)
            raise ValueError(
                f"'{value}' is not a retrieval mode. Accepted modes: {accepted}."
            ) from exc
    if not modes:
        raise ValueError(
            "The MCP mode allow-list is empty, so no client could use the "
            "server. Name at least one mode."
        )
    return tuple(dict.fromkeys(modes))


class McpToolError(Exception):
    """A failure a caller can act on.

    The message is the client's only feedback, so it names the offending
    input and the accepted values rather than saying something failed.
    """


class McpToolset:
    """The read-only capabilities exposed over MCP."""

    def __init__(
        self,
        *,
        workflow: ClaimAnalysisWorkflow,
        corpus: CorpusPort | None = None,
        store: InvestigationStore | None = None,
        allowed_modes: Sequence[RetrievalMode] = DEFAULT_ALLOWED_MODES,
        max_input_chars: int = MCP_MAX_INPUT_CHARS,
        max_top_k: int = MCP_MAX_TOP_K,
        max_list_limit: int = MCP_MAX_LIST_LIMIT,
        source_register: Sequence[SourceSummary] | None = None,
    ) -> None:
        self._workflow = workflow
        self._corpus = corpus
        self._store = store
        self._allowed_modes = tuple(allowed_modes)
        self._max_input_chars = min(max(1, max_input_chars), MCP_MAX_INPUT_CHARS)
        self._max_top_k = min(max(1, max_top_k), MCP_MAX_TOP_K)
        self._max_list_limit = min(max(1, max_list_limit), MCP_MAX_LIST_LIMIT)
        self._source_register = list(source_register or [])

    @property
    def allowed_modes(self) -> tuple[RetrievalMode, ...]:
        """The retrieval modes this server permits a client to ask for."""
        return self._allowed_modes

    # --- capabilities ------------------------------------------------------

    def verify_claim(self, *, text: str, mode: str = RetrievalMode.CORPUS_ONLY.value) -> VerificationResult:
        """Run the bounded investigation workflow over `text`.

        The workflow is the same one the CLI and the HTTP API run, so a
        client gets the same verdicts, the same citations and the same
        stop conditions. What it does not get is the write: the MCP
        workflow is wired without a store, so the run is not persisted.
        """
        submission = self._validate_text(text)
        selected = self._resolve_mode(mode)
        investigation = self._workflow.run(submission, mode=selected)
        result = _to_verification_result(investigation)
        result.notes.extend(self._run_notes(selected))
        result.persisted = self._persisted(investigation.id)
        if result.persisted:
            result.notes.append(
                "This investigation is present in the store; the MCP surface "
                "did not write it."
            )
        return result

    def search_corpus(self, *, query: str, top_k: int = 5) -> CorpusSearchResult:
        """Search the controlled corpus and return ranked excerpts.

        This is the retriever the agent uses internally, exposed so a
        client can look through the corpus itself rather than only reading
        the agent's conclusions.
        """
        cleaned = (query or "").strip()
        if not cleaned:
            raise McpToolError("search_corpus needs a non-empty 'query'.")
        if len(cleaned) > 500:
            raise McpToolError(
                "search_corpus accepts a query of at most 500 characters; "
                f"got {len(cleaned)}."
            )
        count = self._bounded_int("top_k", top_k, 1, self._max_top_k)
        if self._corpus is None:
            return CorpusSearchResult(
                query=cleaned,
                hits=[],
                note="No corpus retriever is wired into this MCP server.",
            )
        hits = self._corpus.search(cleaned, top_k=count)
        if not hits:
            return CorpusSearchResult(
                query=cleaned,
                hits=[],
                note=(
                    "No corpus documents matched this query. The corpus may "
                    "not be indexed, or the query may not match it."
                ),
            )
        return CorpusSearchResult(
            query=cleaned,
            hits=[_to_corpus_hit(item) for item in hits],
            note=f"{len(hits)} corpus excerpt(s) returned.",
        )

    def get_investigation(self, *, investigation_id: str) -> VerificationResult:
        """Return one stored investigation, with its verdicts and evidence."""
        identifier = (investigation_id or "").strip()
        if not identifier:
            raise McpToolError("get_investigation needs a non-empty 'investigation_id'.")
        if self._store is None:
            raise McpToolError("No investigation store is wired into this MCP server.")
        investigation = self._store.get(identifier)
        if investigation is None:
            raise McpToolError(f"No investigation is stored with id '{identifier}'.")
        result = _to_verification_result(investigation)
        result.persisted = True
        result.notes.append("Read from the investigation store; not written by this call.")
        return result

    def list_investigations(self, *, limit: int = 10) -> InvestigationListResult:
        """List the most recent stored investigations."""
        count = self._bounded_int("limit", limit, 1, self._max_list_limit)
        if self._store is None:
            return InvestigationListResult(
                investigations=[],
                note="No investigation store is wired into this MCP server.",
            )
        investigations = self._store.list(limit=count)
        if not investigations:
            return InvestigationListResult(
                investigations=[],
                note="The investigation store holds no investigations.",
            )
        return InvestigationListResult(
            investigations=[_to_investigation_summary(item) for item in investigations],
            note=f"{len(investigations)} investigation(s) returned.",
        )

    def corpus_sources(self) -> list[SourceSummary]:
        """The corpus source register — provenance for every indexed source."""
        return list(self._source_register)

    def stored_investigation(self, *, investigation_id: str) -> str:
        """One stored investigation as JSON, for the resource surface."""
        identifier = (investigation_id or "").strip()
        if not identifier:
            raise McpToolError("A resource path needs a non-empty investigation id.")
        if self._store is None:
            raise McpToolError("No investigation store is wired into this MCP server.")
        investigation = self._store.get(identifier)
        if investigation is None:
            raise McpToolError(f"No investigation is stored with id '{identifier}'.")
        return _to_verification_result(investigation).model_dump_json(indent=2)

    # --- internals ---------------------------------------------------------

    def _validate_text(self, text: str) -> str:
        submission = (text or "").strip()
        if not submission:
            raise McpToolError("verify_claim needs a non-empty 'text'.")
        if len(text) > self._max_input_chars:
            raise McpToolError(
                f"verify_claim accepts at most {self._max_input_chars} characters; "
                f"got {len(text)}."
            )
        return submission

    def _resolve_mode(self, mode: str) -> RetrievalMode:
        """Resolve the requested mode, refusing anything outside the policy.

        A client may narrow the evidence it gets; it may not widen it. The
        allow-list is set by the operator, so a mode the server does not
        offer is refused rather than silently downgraded — a client that
        asked for open-web evidence must not be handed corpus evidence
        instead and left thinking otherwise.
        """
        requested = (mode or "").strip().lower()
        if not requested:
            requested = RetrievalMode.CORPUS_ONLY.value
        try:
            selected = RetrievalMode(requested)
        except ValueError as exc:
            accepted = ", ".join(item.value for item in RetrievalMode)
            raise McpToolError(
                f"'{mode}' is not a retrieval mode. Accepted modes: {accepted}."
            ) from exc
        if selected not in self._allowed_modes:
            allowed = ", ".join(item.value for item in self._allowed_modes)
            raise McpToolError(
                f"Retrieval mode '{selected.value}' is not permitted by this "
                f"MCP server. Permitted modes: {allowed}."
            )
        return selected

    def _run_notes(self, mode: RetrievalMode) -> list[str]:
        notes = [
            "Read-only MCP surface: this run was not persisted, and no "
            "memory consent was changed.",
        ]
        if mode is RetrievalMode.CORPUS_ONLY:
            notes.append(
                "Evidence is limited to the controlled corpus; no open-web "
                "search was performed."
            )
        elif mode is RetrievalMode.GROUNDED:
            notes.append(
                "Evidence combines the controlled corpus with open-web search."
            )
        elif mode is RetrievalMode.UNGROUNDED:
            notes.append("Evidence comes from open-web search only.")
        return notes

    def _persisted(self, investigation_id: str) -> bool:
        """Whether `investigation_id` is present in the store.

        Measured rather than assumed: the MCP workflow is wired without a
        store, so the answer is normally false, and it stays truthful if
        that wiring ever changes.
        """
        if self._store is None or not investigation_id:
            return False
        try:
            return self._store.get(investigation_id) is not None
        except Exception:  # noqa: BLE001 — an unreadable store is not a verdict
            return False

    def _bounded_int(self, name: str, value: int, low: int, high: int) -> int:
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise McpToolError(f"'{name}' must be a whole number; got {value!r}.") from exc
        if number < low or number > high:
            raise McpToolError(f"'{name}' must be between {low} and {high}; got {number}.")
        return number


# --- mapping ---------------------------------------------------------------


def _to_verification_result(investigation: Investigation) -> VerificationResult:
    """Map a domain investigation onto the MCP result model."""
    text_evidence = investigation.text_evidence
    return VerificationResult(
        investigation_id=investigation.id,
        status=investigation.status.value,
        mode=investigation.mode.value,
        persisted=False,
        truncated=bool(text_evidence.truncated) if text_evidence else False,
        steps_taken=investigation.steps_taken,
        created_at=investigation.created_at,
        completed_at=investigation.completed_at,
        document_verdict=(
            _to_verdict_summary(investigation.verdict)
            if investigation.verdict is not None
            else None
        ),
        claims=[
            _to_claim_verdict_summary(item) for item in investigation.claim_verdicts
        ],
        evidence=[_to_evidence_item(item) for item in investigation.evidence],
    )


def _to_verdict_summary(verdict: Verdict | None) -> VerdictSummary | None:
    if verdict is None:
        return None
    return VerdictSummary(
        category=verdict.category.value,
        confidence=verdict.confidence,
        explanation=verdict.explanation,
        citations=[_to_citation_item(item) for item in verdict.citations],
    )


def _to_claim_verdict_summary(claim_verdict: ClaimVerdict) -> ClaimVerdictSummary:
    verdict = claim_verdict.verdict
    return ClaimVerdictSummary(
        claim_id=claim_verdict.sub_claim.claim_id,
        claim=claim_verdict.sub_claim.text,
        category=verdict.category.value,
        confidence=verdict.confidence,
        explanation=verdict.explanation,
        assessment=claim_verdict.assessment,
        stop_reason=claim_verdict.stop_reason,
        iterations=claim_verdict.iterations,
        citations=[_to_citation_item(item) for item in verdict.citations],
        evidence=[_to_evidence_item(item) for item in claim_verdict.evidence],
    )


def _to_citation_item(citation: SourceReference) -> CitationItem:
    return CitationItem(
        title=citation.title,
        url=citation.url,
        source_type=citation.source_type,
        provenance=citation.provenance,
        metadata=_string_map(citation.metadata),
    )


def _to_evidence_item(item: EvidenceDocument) -> EvidenceItem:
    return EvidenceItem(
        title=item.title,
        source=item.source,
        url=item.url,
        score=float(item.score),
        snippet=_snippet(item.text),
        metadata=_string_map(item.metadata),
        untrusted=True,
    )


def _to_corpus_hit(hit: dict[str, Any]) -> CorpusHit:
    return CorpusHit(
        title=str(hit.get("title") or ""),
        source=str(hit.get("source") or ""),
        url=(str(hit["url"]) if hit.get("url") else None),
        score=float(hit.get("score") or 0.0),
        snippet=_snippet(str(hit.get("text") or "")),
        metadata=_string_map(hit.get("metadata") or {}),
        untrusted=True,
    )


def _to_investigation_summary(investigation: Investigation) -> InvestigationSummary:
    category = None
    if investigation.verdict is not None:
        category = investigation.verdict.category.value
    return InvestigationSummary(
        id=investigation.id,
        claim=investigation.claim.text,
        status=investigation.status.value,
        mode=investigation.mode.value,
        category=category,
        steps_taken=investigation.steps_taken,
        created_at=investigation.created_at,
        completed_at=investigation.completed_at,
    )


def _snippet(text: str) -> str:
    """Collapse whitespace and clip an excerpt to a readable length."""
    collapsed = " ".join(str(text or "").split())
    if len(collapsed) <= MCP_SNIPPET_CHARS:
        return collapsed
    return collapsed[: MCP_SNIPPET_CHARS - 3] + "..."


def _string_map(values: dict[str, Any] | None) -> dict[str, str]:
    """Coerce metadata values to strings.

    Corpus metadata comes from JSON, so a value may be a number or a
    nested object; the MCP contract says every value is a string.
    """
    if not values:
        return {}
    return {str(key): str(value) for key, value in values.items()}
