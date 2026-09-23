"""AnalyzeClaimUseCase — drive the claim-verification workflow.

Accepts a factual claim, delegates execution to the injected
`ClaimAnalysisWorkflow` port (implemented by the LangGraph pipeline
adapter), and returns the completed `domain.Investigation`. The
`execute` signature matches the previous `InvestigationService` so the
API router and CLI wiring stay unchanged.
"""

from __future__ import annotations

from src.application.interfaces import ClaimAnalysisWorkflow
from src.domain.models import Investigation


class AnalyzeClaimUseCase:
    """Runs a claim through the claim-verification workflow."""

    def __init__(self, *, workflow: ClaimAnalysisWorkflow) -> None:
        self.workflow = workflow

    def execute(self, claim: str) -> Investigation:
        """Analyse, retrieve for, and verdict on `claim`."""
        return self.workflow.run(claim)