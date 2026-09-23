"""LangGraph node factories — the claim-verification pipeline steps.

Each `build_*_node` returns a plain callable that takes the shared
`InvestigationState` TypedDict and returns a partial-state dict of the
keys it writes. Dependencies (`LLMPort`, `PromptStore`, retriever) are
injected at factory construction time so the graph builder stays a pure
composition function.

Pipeline shape (linear):

    analyze_claim -> retrieve_evidence -> draft_verdict -> finalize
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, TypedDict

from pydantic import BaseModel, Field

from src.application.interfaces import LLMPort, Message, PromptStore
from src.domain.models import (
    Claim,
    ClaimAnalysis,
    EvidenceDocument,
    Investigation,
    InvestigationStatus,
    SourceReference,
    Verdict,
    VerdictCategory,
)

PROMPT_CLAIM_ANALYZER = "claim_analyzer"
PROMPT_VERDICT_GENERATOR = "verdict_generator"

NodeCallable = Callable[[dict[str, Any]], dict[str, Any]]
EvidenceDocumentList = list[EvidenceDocument]


class InvestigationState(TypedDict, total=False):
    """Shared state threaded through the pipeline by LangGraph."""

    claim: str
    analysis: ClaimAnalysis | None
    evidence: EvidenceDocumentList
    verdict: Verdict | None
    investigation: Investigation | None
    steps: int
    trace: list[dict[str, Any]]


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


def build_retrieve_evidence_node(retriever: Any) -> NodeCallable:
    """Node 2 — gather evidence documents from the controlled corpus.

    Deterministic retrieval: the claim itself is the query. Retrieval
    stays free of LLM calls so evidence provenance is always traceable.
    """

    def retrieve_evidence(state: dict[str, Any]) -> dict[str, Any]:
        raw_results = retriever.search(state["claim"], top_k=5)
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


def build_draft_verdict_node(llm: LLMPort, prompts: PromptStore) -> NodeCallable:
    """Node 3 — assess the claim against the retrieved evidence."""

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
                    explanation="No relevant evidence was found in the controlled corpus.",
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
        evidence_blurb = _evidence_context(evidence)
        messages: list[Message] = [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": (
                    f"CLAIM\n{claim}\n\n{analysis_blurb}\n\n"
                    f"EVIDENCE\n{evidence_blurb}"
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
    """Node 4 — assemble the completed `domain.Investigation`."""

    def finalize(state: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        investigation = Investigation(
            id=uuid.uuid4().hex,
            claim=Claim(text=state["claim"]),
            status=InvestigationStatus.COMPLETED,
            steps_taken=state.get("steps", 0) + 1,
            created_at=now,
            completed_at=now,
            analysis=state.get("analysis"),
            verdict=state.get("verdict"),
        )
        return {
            "investigation": investigation,
            "trace": _trace(state, "finalize"),
        }

    return finalize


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
        return "No relevant evidence found in the controlled corpus."
    return "\n\n".join(
        f"[{item.source}] ({item.score} score) {item.text}" for item in evidence
    )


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


def _trace(state: dict[str, Any], node: str) -> list[dict[str, Any]]:
    return [*state.get("trace", []), {"node": node}]