"""AnalyzeClaimUseCase — drive the claim-verification workflow.

Accepts a factual claim and a retrieval mode, delegates execution to the
injected `ClaimAnalysisWorkflow` port (implemented by the LangGraph
pipeline adapter), and returns the completed `domain.Investigation`.
"""

from __future__ import annotations

from src.application.interfaces import (
    ClaimAnalysisWorkflow,
    CorpusPort,
    LLMPort,
    PromptStore,
)
from src.domain.models import Investigation, RetrievalMode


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

    def execute(
        self,
        claim: str,
        *,
        mode: RetrievalMode = RetrievalMode.GROUNDED,
    ) -> Investigation:
        """Analyse and verdict on `claim` using the selected retrieval mode."""
        return self.workflow.run(claim, mode=mode)
