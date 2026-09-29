"""LangGraph state graph assembly and compilation.

`build_pipeline_graph` wires the node factories from
`src.infrastructure.pipeline.nodes` into a compiled, executable
`StateGraph`. It stays a pure composition function: every collaborator
(LLM, prompt store, retriever, search) is passed in by the caller.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from src.application.interfaces import LLMPort, PromptStore, SearchPort
from src.infrastructure.pipeline.nodes import (
    InvestigationState,
    build_analyze_claim_node,
    build_draft_verdict_node,
    build_finalize_node,
    build_retrieve_evidence_node,
    build_web_search_node,
)


def build_pipeline_graph(
    llm: LLMPort,
    prompts: PromptStore,
    retriever: Any,
    search: SearchPort,
) -> Any:
    """Compile the linear claim-verification pipeline.

    Nodes run in order:
        analyze_claim -> retrieve_evidence -> web_search -> draft_verdict -> finalize

    `retriever` exposes corpus `search(query, top_k)`.
    `search` is the live web SearchPort (Tavily / mock).
    """
    builder = StateGraph(InvestigationState)
    builder.add_node("analyze_claim", build_analyze_claim_node(llm, prompts))
    builder.add_node("retrieve_evidence", build_retrieve_evidence_node(retriever))
    builder.add_node("web_search", build_web_search_node(search))
    builder.add_node("draft_verdict", build_draft_verdict_node(llm, prompts))
    builder.add_node("finalize", build_finalize_node())

    builder.add_edge(START, "analyze_claim")
    builder.add_edge("analyze_claim", "retrieve_evidence")
    builder.add_edge("retrieve_evidence", "web_search")
    builder.add_edge("web_search", "draft_verdict")
    builder.add_edge("draft_verdict", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile()
