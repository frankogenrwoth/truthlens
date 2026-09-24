"""AnalyzeClaimUseCase — drive the claim-verification workflow.

Accepts a factual claim, delegates execution to the injected
`ClaimAnalysisWorkflow` port (implemented by the LangGraph pipeline
adapter), and returns the completed `domain.Investigation`. The
`execute` signature matches the previous `InvestigationService` so the
API router and CLI wiring stay unchanged.
"""

from __future__ import annotations

from src.application.interactors import InvestigationService
from src.application.interfaces import (
    ClaimAnalysisWorkflow,
    CorpusPort,
    LLMPort,
    PromptStore,
)
from src.domain.models import Investigation


class AnalyzeClaimUseCase:
    """Runs a claim through the claim-verification workflow."""

    def __init__(
        self,
        *,
        workflow: ClaimAnalysisWorkflow,
        llm: LLMPort | None = None,
        prompts: PromptStore | None = None,
        corpus: CorpusPort | None = None,
    ) -> None:
        self.workflow = workflow
        self.llm = llm
        self.prompts = prompts
        self.corpus = corpus

    def execute(self, claim: str) -> Investigation:
        """Analyse, retrieve for, and verdict on `claim`."""
        return self.workflow.run(claim)

    def execute_grounded(
        self,
        claim: str,
        *,
        top_k: int = 3,
    ) -> Investigation:
        """Backward-compatible grounded-answer entry point.

        Prefer the original `InvestigationService` implementation when the
        required collaborators are available; otherwise fall back to the newer
        workflow adapter and return the best available result.
        """
        if self.llm is not None and self.prompts is not None and self.corpus is not None:
            service = InvestigationService(
                llm=self.llm,
                prompts=self.prompts,
                corpus=self.corpus,
            )
            return service.execute_grounded(claim, top_k=top_k)

        if hasattr(self.workflow, "execute_grounded"):
            return self.workflow.execute_grounded(claim, top_k=top_k)

        return self.execute(claim)