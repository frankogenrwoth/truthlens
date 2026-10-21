"""LangChainTextAdapter — creates and executes the claim-verification workflow.

The adapter sits at the framework boundary: it imports LangGraph, builds
the compiled pipeline graphs from `src.infrastructure.pipeline.graph`, and
executes the graph selected by `RetrievalMode`. It implements the
application-layer `ClaimAnalysisWorkflow` port so use cases never touch
LangChain directly.

It is also where human-in-the-loop runs are driven. A node that asks a
question (the `store_document` approval gate) suspends the graph with
`interrupt()`, which surfaces as `__interrupt__` in the result instead of
the finished state. The adapter owns the loop that turns each pending
question into a terminal prompt and feeds the answer back with
`Command(resume=...)`. Suspending requires a checkpointer and a
`thread_id`, both supplied here: the checkpointer is injected (an
in-memory one by default) and every run gets a fresh thread id so runs
never share state.
"""

from __future__ import annotations

import uuid
from typing import Any

from langgraph.types import Command

from src.application.interfaces import (
    ClaimAnalysisWorkflow,
    InvestigationStore,
    LLMPort,
    PromptStore,
    UserInteractionPort,
)
from src.config import AgentBudget
from src.domain.models import Investigation, RetrievalMode
from src.infrastructure.checkpointer import resolve_checkpointer
from src.infrastructure.pipeline.agent_tools import Critic
from src.infrastructure.pipeline.graph import build_pipeline_graph
from src.infrastructure.tool_gateway import ToolGateway
from src.infrastructure.user_interaction import NonInteractiveUserInteraction


#: Upper bound on prompt rounds per run. Each question carries its own
#: retry budget (so a re-prompt cannot spin forever); this is the backstop
#: for an interaction layer that keeps re-suspending without resolving.
MAX_QUESTION_ROUNDS = 20


def run_with_interactions(
    graph: Any,
    interaction: UserInteractionPort,
    initial_state: dict[str, Any],
    config: dict[str, Any],
    *,
    max_rounds: int = MAX_QUESTION_ROUNDS,
) -> dict[str, Any]:
    """Invoke `graph`, answering every question it suspends on.

    A node that asks something raises `interrupt()`, so `invoke` returns
    the accumulated state carrying `__interrupt__` instead of a finished
    run. Each pending question is handed to `interaction` for display and
    collection, then fed back with `Command(resume=...)` so the node
    replays and picks up the answer where it left off.

    `max_rounds` bounds how many times a run may be re-entered; exceeding
    it means an interaction layer is not converging, and the run is
    abandoned rather than left spinning.
    """
    result = graph.invoke(initial_state, config)
    for _ in range(max_rounds):
        pending = pending_question(result)
        if pending is None:
            return result
        interaction.present(pending)
        answer = interaction.collect()
        result = graph.invoke(Command(resume=answer), config)
    raise RuntimeError(
        f"workflow did not settle after {max_rounds} interaction rounds"
    )


def pending_question(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return the first pending question in a graph result, else ``None``.

    A run that suspended carries its question under `__interrupt__`; a run
    that reached END carries the accumulated state instead.
    """
    interrupts = result.get("__interrupt__") or []
    if not interrupts:
        return None
    value = interrupts[0].value
    return value if isinstance(value, dict) else {"prompt": str(value)}


class LangChainTextAdapter(ClaimAnalysisWorkflow):
    """Executes the compiled LangGraph pipeline for a text."""

    max_question_rounds = MAX_QUESTION_ROUNDS

    def __init__(
        self,
        *,
        llm: LLMPort,
        prompts: PromptStore,
        tools: ToolGateway,
        interaction: UserInteractionPort | None = None,
        store: InvestigationStore | None = None,
        approval_enabled: bool = False,
        checkpointer: Any | None = None,
        budget: AgentBudget | None = None,
        critic: Critic | None = None,
        allowed_tools: list[str] | None = None,
        historical_memory_enabled: bool = True,
    ) -> None:
        self._interaction = interaction or NonInteractiveUserInteraction()
        self._store = store
        self._checkpointer = resolve_checkpointer(checkpointer)
        self._budget = budget
        self._graphs = {
            mode: build_pipeline_graph(
                llm,
                prompts,
                tools,
                mode=mode,
                interaction=self._interaction,
                store=self._store,
                checkpointer=self._checkpointer,
                approval_enabled=approval_enabled,
                budget=budget,
                critic=critic,
                allowed_tools=allowed_tools,
                historical_memory_enabled=historical_memory_enabled,
            )
            for mode in RetrievalMode
        }

    def run(
        self,
        claim: str,
        *,
        mode: RetrievalMode = RetrievalMode.GROUNDED,
    ) -> Investigation:
        """Create and execute the workflow for `claim` under `mode`.

        Suspends on any node that asks the operator something, prompting and
        resuming until the graph reaches END. Returns the completed
        `domain.Investigation` written by `combine_verdicts` — which is
        present whether or not the final `save_verdict` step was approved.

        The argument is named `claim` because that is the port's contract,
        but the pipeline treats it as the submitted *text* and splits it
        into claims itself. Both `claim` and `text` are seeded into the
        state: `text_evidence` prefers `text` and falls back to `claim`,
        so either key works.
        """
        result = run_with_interactions(
            self._graphs[mode],
            self._interaction,
            {"text": claim, "claim": claim, "mode": mode},
            {
                "configurable": {"thread_id": uuid.uuid4().hex},
                "recursion_limit": (self._budget or AgentBudget()).graph_recursion_limit,
            },
            max_rounds=self.max_question_rounds,
        )
        return result["investigation"]
