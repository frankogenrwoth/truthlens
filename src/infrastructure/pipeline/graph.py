"""LangGraph state graph assembly and compilation.

`build_pipeline_graph` wires the node factories from
`src/infrastructure.pipeline.nodes` into a compiled, executable
`StateGraph`. It stays a pure composition function: every collaborator
(LLM, prompt store, tool gateway, user interaction, investigation store)
is passed in by the caller.

The shape is:

    text_evidence -> extract_claims -> for each claim (analyze_claim)
                  -> combine_verdicts -> historical_memory -> save_verdict -> END

Historical memory is optional and read only after the independent verdict
has been built. It is exposed separately in graph state, never passed to
the verdict-generating path. With no store or memory disabled this step
is omitted; storage approval remains a separate decision.

The per-claim fan-out uses `Send`: `extract_claims` returns one `Send`
per `SubClaim`, so each claim is investigated in its own task, in
parallel, with its own tool budget and its own evidence. The tasks join
again at `combine_verdicts`, which is scheduled once every task has
written its verdict.

That fan-out is why `steps`, `trace` and `claim_verdicts` carry
`operator.add` reducers and every node returns a *delta*. Under
last-write-wins, four concurrent claim tasks would each overwrite the
others' counts and three of the four verdicts would vanish.

Retrieval modes no longer change the graph's shape. The mode is read
from the run state and each agent task builds its own tool catalogue from
`ToolPermissions.for_mode`, so a corpus-only run is never shown
`query_web`. The gateway still enforces permissions at call time as well
(defense in depth), and re-raises `PermissionError`.

`save_verdict` is the pipeline's one side-effecting step. It asks for
human approval through `UserInteractionPort`, which suspends the run
with `interrupt()` — so the graph must be compiled with a checkpointer
and driven with a `thread_id` by the caller.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from src.application.interfaces import (
    InvestigationStore,
    LLMPort,
    PromptStore,
    UserInteractionPort,
)
from src.config import AgentBudget
from src.domain.models import RetrievalMode, SubClaim
from src.infrastructure.guardrails import GuardrailService
from src.infrastructure.pipeline.agent_tools import Critic
from src.infrastructure.pipeline.nodes import (
    FANOUT_CLAIM_HINTS,
    FANOUT_CLAIM_ID,
    FANOUT_CLAIM_SPAN,
    FANOUT_CLAIM_TEXT,
    InvestigationState,
    build_analyze_claim_node,
    build_combine_verdicts_node,
    build_extract_claims_node,
    build_historical_memory_node,
    build_store_document_node,
    build_text_evidence_node,
)
from src.infrastructure.tool_gateway import ToolGateway

NODE_TEXT_EVIDENCE = "text_evidence"
NODE_EXTRACT_CLAIMS = "extract_claims"
NODE_ANALYZE_CLAIM = "analyze_claim"
NODE_COMBINE_VERDICTS = "combine_verdicts"
NODE_SAVE_VERDICT = "save_verdict"
NODE_HISTORICAL_MEMORY = "historical_memory"


def _route_claims(
    state: dict[str, Any],
) -> list[Send] | str:
    """Fan out one `analyze_claim` task per extracted claim.

    A text with no testable claims is not a failure and not an exception:
    it routes straight to `combine_verdicts`, which produces an unverified
    verdict explaining that nothing checkable was found. That keeps an
    opinion or an unreadable submission from looking like a bug.

    Each `Send` carries a copy of the shared state plus the four `fanout_*`
    keys identifying which claim that task owns. Copying matters: without
    it every task would work on the last claim in the list.
    """
    sub_claims: list[SubClaim] = list(state.get("sub_claims") or [])
    if not sub_claims:
        return NODE_COMBINE_VERDICTS
    return [
        Send(
            NODE_ANALYZE_CLAIM,
            {
                **state,
                FANOUT_CLAIM_ID: sub_claim.claim_id,
                FANOUT_CLAIM_TEXT: sub_claim.text,
                FANOUT_CLAIM_SPAN: sub_claim.source_span,
                FANOUT_CLAIM_HINTS: list(sub_claim.search_hints),
            },
        )
        for sub_claim in sub_claims
    ]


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
    budget: AgentBudget | None = None,
    critic: Critic | None = None,
    allowed_tools: list[str] | None = None,
    historical_memory_enabled: bool = True,
    guardrail: GuardrailService | None = None,
) -> Any:
    """Compile a text-verification pipeline for ``mode``.

    `budget` bounds each claim's agent loop; it defaults to
    `AgentBudget()` so a caller that has no configuration still gets the
    shipped limits rather than an unbounded loop.

    `save_verdict` is registered only when a `store` is wired — a run
    with no persistence configured never attempts a write, so it never
    asks the operator about one.

    Historical context requires the same injected store and can be disabled
    independently of persistence. It cannot influence a completed verdict.
    """
    if not isinstance(mode, RetrievalMode):
        raise ValueError(f"unsupported retrieval mode: {mode!r}")
    budget = budget or AgentBudget()

    builder = StateGraph(InvestigationState)
    builder.add_node(  # type: ignore[arg-type]
        NODE_TEXT_EVIDENCE,
        build_text_evidence_node(
            max_chars=budget.max_input_chars,
            guardrail=guardrail,
        ),
    )
    builder.add_node(  # type: ignore[arg-type]
        NODE_EXTRACT_CLAIMS,
        build_extract_claims_node(llm, prompts, max_claims=budget.max_claims_per_text),
    )
    builder.add_node(  # type: ignore[arg-type]
        NODE_ANALYZE_CLAIM,
        build_analyze_claim_node(
            llm,
            prompts,
            tools,
            budget=budget,
            critic=critic,
            allowed_tools=allowed_tools,
        ),
    )
    builder.add_node(  # type: ignore[arg-type]
        NODE_COMBINE_VERDICTS, build_combine_verdicts_node(llm, prompts)
    )
    if store is not None:
        if historical_memory_enabled:
            builder.add_node(  # type: ignore[arg-type]
                NODE_HISTORICAL_MEMORY, build_historical_memory_node(store)
            )
        builder.add_node(  # type: ignore[arg-type]
            NODE_SAVE_VERDICT,
            build_store_document_node(
                interaction, store, approval_enabled=approval_enabled
            ),
        )

    def _route_text_evidence(state: dict[str, Any]) -> str:
        if state.get("guardrail_rejected"):
            return NODE_COMBINE_VERDICTS
        return NODE_EXTRACT_CLAIMS

    def _route_combine_verdicts(state: dict[str, Any]) -> str:
        if state.get("guardrail_rejected"):
            return END
        if store is not None and historical_memory_enabled:
            return NODE_HISTORICAL_MEMORY
        return NODE_SAVE_VERDICT if store else END

    builder.add_edge(START, NODE_TEXT_EVIDENCE)
    builder.add_conditional_edges(
        NODE_TEXT_EVIDENCE,
        _route_text_evidence,
        [NODE_EXTRACT_CLAIMS, NODE_COMBINE_VERDICTS],
    )
    builder.add_conditional_edges(
        NODE_EXTRACT_CLAIMS,
        _route_claims,
        [NODE_ANALYZE_CLAIM, NODE_COMBINE_VERDICTS],
    )
    builder.add_edge(NODE_ANALYZE_CLAIM, NODE_COMBINE_VERDICTS)
    if store is not None and historical_memory_enabled:
        builder.add_conditional_edges(
            NODE_COMBINE_VERDICTS,
            _route_combine_verdicts,
            [NODE_HISTORICAL_MEMORY, END],
        )
        builder.add_edge(NODE_HISTORICAL_MEMORY, NODE_SAVE_VERDICT)
    else:
        builder.add_conditional_edges(
            NODE_COMBINE_VERDICTS,
            _route_combine_verdicts,
            [NODE_SAVE_VERDICT if store else END, END],
        )
    if store is not None:
        builder.add_edge(NODE_SAVE_VERDICT, END)

    return builder.compile(checkpointer=checkpointer)
