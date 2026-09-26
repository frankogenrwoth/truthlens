"""AnalyzeClaimUseCase — drive the claim-verification workflow.

Accepts a factual claim, delegates execution to the injected
`ClaimAnalysisWorkflow` port (implemented by the LangGraph pipeline
adapter), and returns the completed `domain.Investigation`.
"""

from __future__ import annotations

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
