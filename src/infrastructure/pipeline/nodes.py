"""LangGraph node factories — the claim-verification pipeline steps.

Each `build_*_node` returns a plain callable that takes the shared
`InvestigationState` TypedDict and returns a partial-state dict of the
keys it writes. Dependencies (`LLMPort`, `PromptStore`, retriever, search)
are injected at factory construction time so the graph builder stays a pure
composition function.

Pipeline shape (linear):

    analyze_claim -> retrieve_evidence -> web_search -> draft_verdict
                  -> finalize -> store_document
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, TypedDict

from pydantic import BaseModel, Field

from src.application.interfaces import (
    InvestigationStore,
    LLMPort,
    Message,
    PromptStore,
    UserInteractionPort,
)
from src.domain.models import (
    Claim,
    ClaimAnalysis,
    EvidenceDocument,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    SourceReference,
    Verdict,
    VerdictCategory,
    WebSearchResponse,
)
from src.domain.permissions import AgentExecutionContext
from src.infrastructure.approval import ApprovalResult, require_approval
from src.infrastructure.tool_gateway import ToolGateway


PROMPT_CLAIM_ANALYZER = "claim_analyzer"
PROMPT_VERDICT_GENERATOR = "verdict_generator"

TOOL_STORE_DOCUMENT = "store_document"

NodeCallable = Callable[[dict[str, Any]], dict[str, Any]]
EvidenceDocumentList = list[EvidenceDocument]


class InvestigationState(TypedDict, total=False):
    """Shared state threaded through the pipeline by LangGraph."""

    claim: str
    mode: RetrievalMode
    analysis: ClaimAnalysis | None
    evidence: EvidenceDocumentList
    web_answer: str | None
    verdict: Verdict | None
    investigation: Investigation | None
    steps: int
    trace: list[dict[str, Any]]
    store_status: str | None
    store_record_id: str | None
    store_auto_approved: bool


class ClaimAnalysisModel(BaseModel):
    """Structured schema the model must fill for claim analysis (JSON mode)."""

    claim_summary: str = ""
    entities: list[str] = Field(default_factory=list)
    propositions: list[str] = Field(default_factory=list)


class VerdictModel(BaseModel):
    """Structured schema the model must fill for the verdict (JSON mode)."""

    category: str = VerdictCategory.UNVERIFIED.value
    confidence: float | None = None
    explanation: str = ""


def build_analyze_claim_node(llm: LLMPort, prompts: PromptStore) -> NodeCallable:
    """Node 1 — break the claim into a structured `ClaimAnalysis`."""

    def analyze_claim(state: dict[str, Any]) -> dict[str, Any]:
        prompt = prompts.get(PROMPT_CLAIM_ANALYZER)
        messages: list[Message] = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": state["claim"]},
        ]
        analysis = _try_structured_analysis(llm, messages)
        return {
            "analysis": analysis,
            "steps": state.get("steps", 0) + 1,
            "trace": _trace(state, "analyze_claim"),
        }

    return analyze_claim


def build_retrieve_evidence_node(tools: ToolGateway) -> NodeCallable:
    """Node 2 — gather evidence documents from the controlled corpus.

    Deterministic retrieval: the claim itself is the query. Retrieval
    stays free of LLM calls so evidence provenance is always traceable.
    Unauthorized modes raise `PermissionError` (defense in depth).
    """

    def retrieve_evidence(state: dict[str, Any]) -> dict[str, Any]:
        context = _execution_context(state)
        raw_results = tools.execute_corpus_search(
            context, state["claim"], top_k=5
        )
        evidence = [
            EvidenceDocument(
                title=item["title"],
                source=item["source"],
                url=item.get("url"),
                text=item["text"],
                score=float(item.get("score", 0.0)),
                metadata=item.get("metadata") or {},
            )
            for item in raw_results
        ]
        return {
            "evidence": evidence,
            "steps": state.get("steps", 0) + 1,
            "trace": _trace(state, "retrieve_evidence"),
        }

    return retrieve_evidence


def build_web_search_node(tools: ToolGateway) -> NodeCallable:
    """Node 3 — live open-web search via the authorized search port.

    Appends web hits to existing corpus evidence and stores Tavily's
    ``include_answer`` summary on ``web_answer`` for the verdict step.
    Transport failures are non-fatal; permission denials are not swallowed.
    """

    def web_search(state: dict[str, Any]) -> dict[str, Any]:
        claim = state["claim"]
        context = _execution_context(state)
        try:
            response = tools.execute_web_search(
                context,
                claim,
                search_depth="advanced",
                include_answer="basic",
            )
        except PermissionError:
            raise
        except Exception:  # noqa: BLE001 — live search must not abort the pipeline
            response = WebSearchResponse(query=claim, answer=None, results=[])

        web_docs = [
            EvidenceDocument(
                title=item.title,
                source="web_search",
                url=item.url,
                text=item.content,
                score=float(item.score),
                metadata={
                    "source_type": "web_search",
                    "result_id": item.result_id or "",
                    "published_date": item.published_date or "",
                    "favicon": item.favicon or "",
                },
            )
            for item in response.results
        ]
        evidence = [*(state.get("evidence") or []), *web_docs]
        return {
            "evidence": evidence,
            "web_answer": response.answer,
            "steps": state.get("steps", 0) + 1,
            "trace": _trace(state, "web_search"),
        }

    return web_search


def build_draft_verdict_node(llm: LLMPort, prompts: PromptStore) -> NodeCallable:
    """Node 4 — assess the claim against corpus + web evidence."""

    def draft_verdict(state: dict[str, Any]) -> dict[str, Any]:
        evidence: EvidenceDocumentList = state.get("evidence", [])
        citations = [
            SourceReference(
                title=item.title,
                url=item.url,
                source_type=item.source,
                provenance=item.source,
                metadata=item.metadata,
            )
            for item in evidence
        ]
        if not evidence:
            return {
                "verdict": Verdict(
                    category=VerdictCategory.UNVERIFIED,
                    confidence=None,
                    explanation=(
                        "No relevant evidence was found in the controlled "
                        "corpus or live web search."
                    ),
                    citations=citations,
                ),
                "steps": state.get("steps", 0) + 1,
                "trace": _trace(state, "draft_verdict"),
            }

        prompt = prompts.get(PROMPT_VERDICT_GENERATOR)
        claim = state["claim"]
        analysis = state.get("analysis")
        analysis_blurb = (
            f"ANALYSIS\n{analysis.claim_summary}\nPropositions: "
            + "; ".join(analysis.propositions)
            if analysis is not None
            else "ANALYSIS\n(not available)"
        )
        web_answer = state.get("web_answer")
        web_blurb = (
            f"WEB SEARCH SUMMARY\n{web_answer}\n\n"
            if web_answer
            else ""
        )
        evidence_blurb = _evidence_context(evidence)
        messages: list[Message] = [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": (
                    f"CLAIM\n{claim}\n\n{analysis_blurb}\n\n"
                    f"{web_blurb}EVIDENCE\n{evidence_blurb}"
                ),
            },
        ]
        verdict = _try_structured_verdict(llm, messages, citations)
        return {
            "verdict": verdict,
            "steps": state.get("steps", 0) + 1,
            "trace": _trace(state, "draft_verdict"),
        }

    return draft_verdict


def build_finalize_node() -> NodeCallable:
    """Node 5 — assemble the completed `domain.Investigation`."""

    def finalize(state: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        context = _execution_context(state)
        investigation = Investigation(
            id=uuid.uuid4().hex,
            claim=Claim(text=state["claim"]),
            status=InvestigationStatus.COMPLETED,
            steps_taken=state.get("steps", 0) + 1,
            created_at=now,
            completed_at=now,
            mode=context.mode,
            analysis=state.get("analysis"),
            verdict=state.get("verdict"),
            evidence=list(state.get("evidence") or []),
        )
        return {
            "investigation": investigation,
            "trace": _trace(state, "finalize"),
        }

    return finalize


def build_store_document_node(
    interaction: UserInteractionPort,
    store: InvestigationStore,
    *,
    approval_enabled: bool = True,
) -> NodeCallable:
    """Node 6 — persist the finished investigation (`store_document`).

    The pipeline's only side-effecting step: it writes the completed
    `Investigation` to durable storage, so it runs behind a human approval
    gate (`require_approval`). When `approval_enabled` is false the gate is
    skipped entirely and the write proceeds — authorization for the tool
    still comes from `ToolPermissions`, this only controls consent.

    Refusal is not an error: a declined or non-answerable gate records
    `store_status="declined"` and the run continues, so the operator still
    gets their verdict in the output. Storage failures are likewise
    swallowed and recorded rather than discarding a completed analysis.
    """

    def store_document(state: dict[str, Any]) -> dict[str, Any]:
        investigation = state.get("investigation")
        base: dict[str, Any] = {
            "steps": state.get("steps", 0) + 1,
            "store_record_id": None,
            "trace": _trace(state, "store_document"),
        }
        if investigation is None:
            return {**base, "store_status": "skipped"}

        if approval_enabled:
            approval = require_approval(
                interaction,
                tool=TOOL_STORE_DOCUMENT,
                prompt=(
                    "Allow this agent to save the finished investigation "
                    "to the local database?"
                ),
                detail=_store_detail(investigation),
            )
        else:
            approval = ApprovalResult.granted("approve_store_document", auto=True)

        base["store_auto_approved"] = approval.auto
        if not approval.approved:
            return {**base, "store_status": "declined"}

        try:
            record_id = store.save(investigation)
        except Exception:  # noqa: BLE001 — a failed write must not lose the verdict
            return {**base, "store_status": "failed"}
        return {**base, "store_status": "stored", "store_record_id": record_id}

    return store_document


def _try_structured_analysis(llm: LLMPort, messages: list[Message]) -> ClaimAnalysis:
    try:
        model = llm.complete_structured(messages, ClaimAnalysisModel)
        return ClaimAnalysis(**model.model_dump())
    except Exception:  # noqa: BLE001 — fall back to plain text + permissive parse
        text = llm.complete_text(messages)
        return _parse_unstructured(text)


def _try_structured_verdict(
    llm: LLMPort,
    messages: list[Message],
    citations: list[SourceReference],
) -> Verdict:
    try:
        model = llm.complete_structured(messages, VerdictModel)
        return Verdict(
            category=_category(model.category),
            confidence=model.confidence,
            explanation=model.explanation.strip() or "Assessment produced by the model.",
            citations=citations,
        )
    except Exception:  # noqa: BLE001 — never fail the workflow over a model hiccup
        return Verdict(
            category=VerdictCategory.UNVERIFIED,
            confidence=None,
            explanation=(
                "The model could not produce a structured verdict; "
                "evidence is listed below for manual inspection."
            ),
            citations=citations,
        )


def _category(value: str) -> VerdictCategory:
    try:
        return VerdictCategory(value.strip().lower())
    except ValueError:
        return VerdictCategory.UNVERIFIED


def _evidence_context(evidence: EvidenceDocumentList) -> str:
    if not evidence:
        return "No relevant evidence found."
    parts: list[str] = []
    for item in evidence:
        url = f" url={item.url}" if item.url else ""
        parts.append(
            f"[{item.source}]{url} ({item.score:.3f} score) {item.text}"
        )
    return "\n\n".join(parts)


def _parse_unstructured(text: str) -> ClaimAnalysis:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`").strip()
        stripped = re.sub(r"^json", "", stripped, flags=re.IGNORECASE).strip()
    try:
        data = json.loads(stripped)
        return ClaimAnalysis(
            claim_summary=str(data.get("claim_summary") or text.strip()),
            entities=[str(item) for item in data.get("entities", [])],
            propositions=[str(item) for item in data.get("propositions", [])],
        )
    except (json.JSONDecodeError, TypeError, ValueError):
        return ClaimAnalysis(claim_summary=text.strip())


def _execution_context(state: dict[str, Any]) -> AgentExecutionContext:
    raw_mode = state.get("mode", RetrievalMode.GROUNDED)
    mode = (
        raw_mode
        if isinstance(raw_mode, RetrievalMode)
        else RetrievalMode(str(raw_mode))
    )
    return AgentExecutionContext(mode=mode)


def _trace(state: dict[str, Any], node: str) -> list[dict[str, Any]]:
    return [*state.get("trace", []), {"node": node}]


def _store_detail(investigation: Investigation) -> str:
    """One-line summary of what a save would write, shown with the prompt."""
    verdict = investigation.verdict
    category = verdict.category.value if verdict is not None else "no verdict"
    return (
        f'record "{investigation.claim.text[:80]}" '
        f"({investigation.mode.value} mode, {category})"
    )
