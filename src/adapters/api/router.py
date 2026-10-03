"""Route definitions for the TruthLens HTTP API.

`build_api_router(container)` returns an `APIRouter` whose handlers
delegate to the application layer through `container.service` /
`container.store`. Dependencies that have not been implemented yet are
reported as HTTP 501 (Not Implemented) so the API surface is honest
while the domain/application layers are built out.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from src.adapters.api.schemas import (
    ClaimAnalysisResponse,
    ClaimVerdictResponse,
    CreateInvestigationRequest,
    EvidenceDocumentResponse,
    InvestigationResponse,
    SubClaimResponse,
)
from src.container import Container
from src.domain.models import RetrievalMode

SERVICE_NOT_READY = HTTPException(
    status_code=501,
    detail="Claim-verification workflow is not wired yet.",
)
STORE_NOT_READY = HTTPException(
    status_code=501,
    detail="InvestigationStore is not implemented yet — wired to the port only.",
)


def build_api_router(container: Container) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["investigations"])

    @router.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        """Liveness probe — no dependencies, always responds."""
        return {"status": "ok", "service": "truthlens"}

    @router.post(
        "/investigations",
        response_model=InvestigationResponse,
        status_code=201,
        summary="Verify a factual claim",
    )
    def create_investigation(
        request: CreateInvestigationRequest,
    ) -> InvestigationResponse:
        """Run the bounded investigation workflow for a claim."""
        service = container.service()
        if service is None:
            raise SERVICE_NOT_READY
        try:
            mode = RetrievalMode(request.mode.strip().lower())
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=(
                    "mode must be one of: grounded, ungrounded, corpus-only"
                ),
            ) from exc
        investigation = service.execute(request.claim, mode=mode)
        return _to_investigation_response(investigation)

    @router.get(
        "/investigations/{investigation_id}",
        response_model=InvestigationResponse,
        summary="Fetch a stored investigation",
    )
    def get_investigation(investigation_id: str) -> InvestigationResponse:
        store = container.store()
        if store is None:
            raise STORE_NOT_READY
        investigation = store.get(investigation_id)
        if investigation is None:
            raise HTTPException(status_code=404, detail="Investigation not found")
        return _to_investigation_response(investigation)

    @router.get(
        "/investigations",
        response_model=list[InvestigationResponse],
        summary="List recent investigations",
    )
    def list_investigations() -> list[InvestigationResponse]:
        store = container.store()
        if store is None:
            raise STORE_NOT_READY
        return [_to_investigation_response(item) for item in store.list()]

    return router


def _to_investigation_response(investigation: object) -> InvestigationResponse:
    """Map a `domain.Investigation` to the API response DTO.

    The domain layer is not implemented yet; this uses the identity of
    the fields the domain aggregate is specified to carry.
    """
    verdict_raw = getattr(investigation, "verdict", None)
    analysis_raw = getattr(investigation, "analysis", None)
    evidence_raw = getattr(investigation, "evidence", None) or []
    return InvestigationResponse(
        id=getattr(investigation, "id"),
        claim=getattr(investigation, "claim").text,
        status=getattr(investigation, "status").value,
        mode=getattr(
            getattr(investigation, "mode", None),
            "value",
            getattr(investigation, "mode", "grounded"),
        ),
        steps_taken=getattr(investigation, "steps_taken", 0),
        analysis=(
            ClaimAnalysisResponse(
                claim_summary=analysis_raw.claim_summary,
                entities=list(analysis_raw.entities),
                propositions=list(analysis_raw.propositions),
            )
            if analysis_raw is not None
            else None
        ),
        evidence=[
            EvidenceDocumentResponse(
                title=item.title,
                source=item.source,
                url=item.url,
                text=item.text,
                score=float(item.score),
                metadata=getattr(item, "metadata", {}) or {},
            )
            for item in evidence_raw
        ],
        verdict=(
            {
                "category": verdict_raw.category.value,
                "confidence": verdict_raw.confidence,
                "explanation": verdict_raw.explanation,
                "citations": [
                    _to_citation_response(c) for c in verdict_raw.citations
                ],
            }
            if verdict_raw is not None
            else None
        ),
        sub_claims=[
            SubClaimResponse(
                claim_id=claim.claim_id,
                text=claim.text,
                source_span=claim.source_span,
                entities=list(claim.entities),
                search_hints=list(claim.search_hints),
            )
            for claim in (getattr(investigation, "sub_claims", None) or [])
        ],
        claim_verdicts=[
            _to_claim_verdict_response(claim_verdict)
            for claim_verdict in (getattr(investigation, "claim_verdicts", None) or [])
        ],
        created_at=getattr(investigation, "created_at"),
        completed_at=getattr(investigation, "completed_at", None),
    )


def _to_citation_response(citation: object) -> dict[str, object]:
    return {
        "title": citation.title,
        "url": citation.url,
        "source_type": getattr(citation.source_type, "value", citation.source_type),
        "provenance": citation.provenance,
        "metadata": getattr(citation, "metadata", {}) or {},
    }


def _to_claim_verdict_response(claim_verdict: object) -> ClaimVerdictResponse:
    """Map one `domain.ClaimVerdict`, keeping its evidence its own.

    The per-claim evidence is repeated rather than referenced by index into
    the document-level union: a client rendering one claim's verdict should
    not have to filter the union by source to find what supported it.
    """
    verdict = claim_verdict.verdict
    return ClaimVerdictResponse(
        claim_id=claim_verdict.sub_claim.claim_id,
        claim=claim_verdict.sub_claim.text,
        category=verdict.category.value,
        confidence=verdict.confidence,
        explanation=verdict.explanation,
        assessment=getattr(claim_verdict, "assessment", "") or "",
        stop_reason=getattr(claim_verdict, "stop_reason", "") or "",
        iterations=getattr(claim_verdict, "iterations", 0),
        citations=[_to_citation_response(c) for c in verdict.citations],
        evidence=[
            EvidenceDocumentResponse(
                title=item.title,
                source=item.source,
                url=item.url,
                text=item.text,
                score=float(item.score),
                metadata=getattr(item, "metadata", {}) or {},
            )
            for item in claim_verdict.evidence
        ],
    )