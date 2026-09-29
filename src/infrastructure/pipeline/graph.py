"""LangGraph state graph assembly and compilation.

`build_pipeline_graph` wires the node factories from
`src.infrastructure.pipeline.nodes` into a compiled, executable
`StateGraph`. It stays a pure composition function: every collaborator
(LLM, prompt store, tool gateway) is passed in by the caller.

Unauthorized retrieval tools are not registered for the selected
`RetrievalMode` (primary control). The tool gateway still enforces
permissions at call time (defense in depth).

Modes:

    grounded:     analyze -> retrieve_evidence -> web_search -> draft -> finalize
    ungrounded:   analyze -> web_search -> draft -> finalize
    corpus-only:  analyze -> retrieve_evidence -> draft -> finalize
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from src.application.interfaces import LLMPort, PromptStore
from src.domain.models import RetrievalMode
from src.domain.permissions import ToolPermissions
from src.infrastructure.pipeline.nodes import (
    InvestigationState,
    build_analyze_claim_node,
    build_draft_verdict_node,
    build_finalize_node,
    build_retrieve_evidence_node,
    build_web_search_node,
)
from src.infrastructure.tool_gateway import ToolGateway


def build_pipeline_graph(
    llm: LLMPort,
    prompts: PromptStore,
    tools: ToolGateway,
    *,
    mode: RetrievalMode = RetrievalMode.GROUNDED,
) -> Any:
    """Compile a claim-verification pipeline for ``mode``.

    Only tools permitted by `ToolPermissions.for_mode(mode)` are added to
    the graph, so the agent never sees unauthorized retrieval capabilities.
    """
    permissions = ToolPermissions.for_mode(mode)

    builder = StateGraph(InvestigationState)
    builder.add_node("analyze_claim", build_analyze_claim_node(llm, prompts))
    if permissions.corpus_search:
        builder.add_node("retrieve_evidence", build_retrieve_evidence_node(tools))
    if permissions.web_search:
        builder.add_node("web_search", build_web_search_node(tools))
    builder.add_node("draft_verdict", build_draft_verdict_node(llm, prompts))
    builder.add_node("finalize", build_finalize_node())

    builder.add_edge(START, "analyze_claim")
    if mode is RetrievalMode.GROUNDED:
        builder.add_edge("analyze_claim", "retrieve_evidence")
        builder.add_edge("retrieve_evidence", "web_search")
        builder.add_edge("web_search", "draft_verdict")
    elif mode is RetrievalMode.UNGROUNDED:
        builder.add_edge("analyze_claim", "web_search")
        builder.add_edge("web_search", "draft_verdict")
    elif mode is RetrievalMode.CORPUS_ONLY:
        builder.add_edge("analyze_claim", "retrieve_evidence")
        builder.add_edge("retrieve_evidence", "draft_verdict")
    else:  # pragma: no cover — enum exhaustiveness guard
        raise ValueError(f"unsupported retrieval mode: {mode!r}")

    builder.add_edge("draft_verdict", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile()
