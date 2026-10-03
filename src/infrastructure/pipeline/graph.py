"""LangGraph state graph assembly and compilation.

`build_pipeline_graph` wires the node factories from
`src.infrastructure.pipeline.nodes` into a compiled, executable
`StateGraph`. It stays a pure composition function: every collaborator
(LLM, prompt store, tool gateway, user interaction, investigation store) is
passed in by the caller.

Unauthorized retrieval tools are not registered for the selected
`RetrievalMode` (primary control). The tool gateway still enforces
permissions at call time (defense in depth).

`store_document` is the pipeline's one side-effecting tool. It asks for
human approval through `UserInteractionPort`, which suspends the run with
`interrupt()` — so the graph must be compiled with a checkpointer and
driven with a `thread_id` by the caller.

Modes:

    grounded:     analyze -> retrieve_evidence -> web_search -> draft -> finalize
    ungrounded:   analyze -> web_search -> draft -> finalize
    corpus-only:  analyze -> retrieve_evidence -> draft -> finalize

    every mode ends: ... -> finalize -> store_document
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from src.application.interfaces import (
    InvestigationStore,
    LLMPort,
    PromptStore,
    UserInteractionPort,
)
from src.domain.models import RetrievalMode
from src.domain.permissions import ToolPermissions
from src.infrastructure.pipeline.nodes import (
    InvestigationState,
    build_analyze_claim_node,
    build_draft_verdict_node,
    build_finalize_node,
    build_retrieve_evidence_node,
    build_store_document_node,
    build_web_search_node,
)
from src.infrastructure.tool_gateway import ToolGateway

"""
new updated tool design

for the update we shall go like this

text_evidence  ->  extract_claims  ->  for each claim (analyze_claim )  -> combine_verdicts  -> save_verdict  ->  end


analyze_claim is a single agent call that has a query_corpus and query_web tool and another tool is going to be a critic, stop conditions should be there 
"""


def build_pipeline_graph(
    llm: LLMPort,
    prompts: PromptStore,
    tools: ToolGateway,
    *,
    mode: RetrievalMode = RetrievalMode.GROUNDED,
    interaction: UserInteractionPort,
    store: InvestigationStore | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    approval_enabled: bool = True,
) -> Any:
    """Compile a claim-verification pipeline for ``mode``.

    Only tools permitted by `ToolPermissions.for_mode(mode)` are added to
    the graph, so the agent never sees unauthorized retrieval capabilities.
    The side-effecting `store_document` node is registered only when a
    `store` is wired — a run with no persistence configured never attempts
    a write, so it never asks the operator about one.
    """
    permissions = ToolPermissions.for_mode(mode)

    builder = StateGraph(InvestigationState)
    builder.add_node("analyze_claim", build_analyze_claim_node(llm, prompts))  # type: ignore[]
    if permissions.corpus_search:
        builder.add_node("retrieve_evidence", build_retrieve_evidence_node(tools))  # type: ignore[]
    if permissions.web_search:
        builder.add_node("web_search", build_web_search_node(tools))  # type: ignore[]
    builder.add_node("draft_verdict", build_draft_verdict_node(llm, prompts))  # type: ignore[]
    builder.add_node("finalize", build_finalize_node())  # type: ignore[]
    if store is not None:
        builder.add_node(
            "store_document",
            build_store_document_node(  # type: ignore[]
                interaction, store, approval_enabled=approval_enabled
            ),
        )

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
    if store is not None:
        builder.add_edge("finalize", "store_document")
        builder.add_edge("store_document", END)
    else:
        builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)
