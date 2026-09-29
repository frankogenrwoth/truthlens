"""LangChainTextAdapter — creates and executes the claim-verification workflow.

The adapter sits at the framework boundary: it imports LangGraph, builds
the compiled pipeline graph from `src.infrastructure.pipeline.graph`, and
executes it with an initial state. It implements the application-layer
`ClaimAnalysisWorkflow` port so use cases never touch LangChain directly.
"""

from __future__ import annotations

from typing import Any

from src.application.interfaces import (
    ClaimAnalysisWorkflow,
    LLMPort,
    PromptStore,
    SearchPort,
)
from src.domain.models import Investigation
from src.infrastructure.pipeline.graph import build_pipeline_graph


class LangChainTextAdapter(ClaimAnalysisWorkflow):
    """Executes the compiled LangGraph pipeline for a claim."""

    def __init__(
        self,
        *,
        llm: LLMPort,
        prompts: PromptStore,
        retriever: Any,
        search: SearchPort,
    ) -> None:
        self._graph = build_pipeline_graph(llm, prompts, retriever, search)

    def run(self, claim: str) -> Investigation:
        """Create and execute the workflow for `claim`.

        Returns the completed `domain.Investigation` written by the
        pipeline's `finalize` node.
        """
        result = self._graph.invoke({"claim": claim})
        return result["investigation"]