"""LangChainTextAdapter — creates and executes the claim-verification workflow.

The adapter sits at the framework boundary: it imports LangGraph, builds
the compiled pipeline graphs from `src.infrastructure.pipeline.graph`, and
executes the graph selected by `RetrievalMode`. It implements the
application-layer `ClaimAnalysisWorkflow` port so use cases never touch
LangChain directly.
"""

from __future__ import annotations

from src.application.interfaces import (
    ClaimAnalysisWorkflow,
    LLMPort,
    PromptStore,
)
from src.domain.models import Investigation, RetrievalMode
from src.infrastructure.pipeline.graph import build_pipeline_graph
from src.infrastructure.tool_gateway import ToolGateway


class LangChainTextAdapter(ClaimAnalysisWorkflow):
    """Executes the compiled LangGraph pipeline for a claim."""

    def __init__(
        self,
        *,
        llm: LLMPort,
        prompts: PromptStore,
        tools: ToolGateway,
    ) -> None:
        self._graphs = {
            mode: build_pipeline_graph(llm, prompts, tools, mode=mode)
            for mode in RetrievalMode
        }

    def run(
        self,
        claim: str,
        *,
        mode: RetrievalMode = RetrievalMode.GROUNDED,
    ) -> Investigation:
        """Create and execute the workflow for `claim` under `mode`.

        Returns the completed `domain.Investigation` written by the
        pipeline's `finalize` node.
        """
        graph = self._graphs[mode]
        result = graph.invoke({"claim": claim, "mode": mode})
        return result["investigation"]
