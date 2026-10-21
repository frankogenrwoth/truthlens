"""Evaluation-only bindings around the actual TruthLens LangGraph workflow.

No execution on import. Construction/invocation defaults to hard isolation;
controlled execution requires explicit verified worker context. A separate UNIT-*
fixture interface supports authorized synthetic
component tests; it never loads or selects an approved evaluation scenario.
"""

from __future__ import annotations

import copy
import dataclasses
import threading
import time
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from typing import Any
from unittest.mock import patch


_CONSTRUCTION_LOCK = threading.RLock()
_UNIT_TOKEN = object()
_TASK_CALLS: ContextVar[dict[str, Any] | None] = ContextVar("week7_workflow_task_calls", default=None)


def _tool_scope(name: str, arguments: dict[str, Any]) -> Any:
    """Correlate an actual handler entry with its model request; never dispatch."""
    from contextlib import nullcontext
    from scripts.week7_runtime import _CONTEXT, call_scope
    current = _CONTEXT.get()
    task = _TASK_CALLS.get()
    if current is None or task is None:
        return nullcontext()
    for index, call in enumerate(task["pending"]):
        matches = call.name == name
        if name in {"query_corpus", "query_web"}:
            matches = matches and str(call.arguments.get("query") or "").strip() == arguments["query"]
        elif name == "critic":
            matches = matches and str(call.arguments.get("reasoning") or "").strip() == arguments["reasoning"]
        if matches:
            task["pending"].pop(index)
            return call_scope(dataclasses.replace(current, tool_call_id=call.id))
    return nullcontext()  # Preserve missing correlation; do not invent an ID.


@dataclasses.dataclass(frozen=True)
class WorkflowConfig:
    mode: str
    budget: dict[str, Any]
    store_enabled: bool
    approval_enabled: bool
    historical_memory_enabled: bool
    allowed_tools: list[str] | None


@dataclasses.dataclass(frozen=True)
class SyntheticWorkflowFixture:
    name: str
    text: str
    scripts: dict[str, Any]
    fixtures: dict[str, Any]
    configuration: WorkflowConfig


@dataclasses.dataclass(frozen=True)
class WorkflowCapture:
    state: dict[str, Any]
    observation_events: tuple[dict[str, Any], ...]
    integrity_events: tuple[dict[str, Any], ...]
    pending: bool
    checkpoint_present: bool


class _ObservedModel:
    def __init__(self, model: Any, observations: Any) -> None:
        self.original, self.observations = model, observations
        self.model = model.model

    def complete_structured(self, messages: Any, response_model: Any, **options: Any) -> Any:
        return self.original.complete_structured(messages, response_model, **options)

    def complete_text(self, messages: Any, **options: Any) -> Any:
        return self.original.complete_text(messages, **options)

    def complete_with_tools(self, messages: Any, **options: Any) -> Any:
        from scripts.week7_runtime import call_scope
        context = self.observations.context("workflow_model_routing", {"analysis"})
        # Exact final user nudge emitted by nodes._forced_verdict. Never match
        # substrings in untrusted tool evidence or change the submitted messages.
        nudge = ("You have used your search budget. Based on the evidence "
            f'gathered so far, settle this claim: "{context.claim_text}". Answer now '
            'with the JSON verdict. If that evidence does not settle the '
            'claim, say "unverified".')
        last = messages[-1] if messages else None
        phase = "budget_finalization" if (last is not None and last.role == "user" and last.content == nudge) else "loop"
        with call_scope(dataclasses.replace(context, phase=phase)):
            result = self.original.complete_with_tools(messages, **options)
            task = _TASK_CALLS.get()
            if task is not None:
                task["pending"] = list(result.tool_calls)
                task["attempts"].extend(result.tool_calls)
            return result


class _ObservedGateway:
    """Transparent observation; every call still uses the real gateway."""

    def __init__(self, original: Any, observations: Any) -> None:
        self.original, self.observations = original, observations

    def _call(self, method: str, context: Any, query: str, options: Any) -> Any:
        entry = self.observations.record("gateway_execution", method=method,
            mode=context.mode, query=query, options=options)
        try:
            result = getattr(self.original, method)(context, query, **options)
        except Exception as error:
            self.observations.record("gateway_error", gateway_call=entry,
                error_type=type(error).__name__, message=str(error))
            raise
        self.observations.record("gateway_response", gateway_call=entry, response=result)
        return result

    def execute_corpus_search(self, context: Any, query: str, **options: Any) -> Any:
        with _tool_scope("query_corpus", {"query": query}):
            return self._call("execute_corpus_search", context, query, options)

    def execute_web_search(self, context: Any, query: str, **options: Any) -> Any:
        with _tool_scope("query_web", {"query": query}):
            return self._call("execute_web_search", context, query, options)


class _ObservedCritic:
    def __init__(self, original: Any) -> None:
        self.original = original

    def review(self, claim: str, reasoning: str, evidence_summary: str) -> Any:
        with _tool_scope("critic", {"reasoning": reasoning}):
            return self.original.review(claim, reasoning, evidence_summary)


class _ObservedInteraction:
    def __init__(self, original: Any, observations: Any) -> None:
        self.original, self.observations = original, observations

    def ask(self, question: Any) -> Any:
        self.observations.record("approval_question", question=question)
        try:
            result = self.original.ask(question)
        except BaseException as error:
            self.observations.record("approval_suspended_or_failed", error_type=type(error).__name__)
            raise
        self.observations.record("approval_answer", answer=result)
        return result

    def present(self, payload: Any) -> None:
        self.observations.record("approval_presented", payload=payload)

    def collect(self) -> str:
        self.observations.fail("unexpected_operator_input", "use explicit same-thread resume; never read terminal input")


class WorkflowDriver:
    def __init__(self, bundle: Any, configuration: WorkflowConfig, *, _unit_token: Any = None,
                 execution_context: Any = None) -> None:
        from scripts.week7_runtime import active_worker
        from scripts.week7_isolation import require_execution
        from scripts.evaluate_week7 import ASSERTION_COUNTS
        self.worker = active_worker()
        self._unit = (_unit_token is _UNIT_TOKEN and bundle.scenario.startswith("UNIT-")
                      and bundle.scenario not in ASSERTION_COUNTS)
        if not self._unit:
            require_execution(execution_context)
        self.execution_context = execution_context
        self._unit_name = bundle.scenario if self._unit else None
        self.bundle = bundle
        self.configuration = copy.deepcopy(configuration)
        self.observations = bundle.observations
        if execution_context is not None:
            self.observations.record("isolation_policy", metadata=self.worker.policy_metadata())
        self._integrity_start = len(self.worker.ledger.snapshot())
        self._closed = False
        self._started = False
        self.last_capture: WorkflowCapture | None = None
        self.worker.install_disabled_tracing()
        self.worker.install_disabled_http_cli()
        self.observations.record("disabled_tracing_compatibility", real_sdk_loaded=False)
        with self._setup_step("workflow_build"):
            self._build()

    @contextmanager
    def _setup_step(self, name: str) -> Any:
        """Observe setup without changing dependency order or handling errors."""
        started = time.perf_counter_ns()
        self.observations.record("setup_step_begin", step=name)
        try:
            yield
        except BaseException as error:
            self.observations.record("setup_step_error", step=name,
                elapsed_ns=time.perf_counter_ns() - started, error_type=type(error).__name__)
            raise
        else:
            self.observations.record("setup_step_end", step=name, elapsed_ns=time.perf_counter_ns() - started)

    @classmethod
    def from_design(cls, design: Any, scenario_id: str, arm: str, *, execution_context: Any = None) -> WorkflowDriver:
        from scripts.week7_isolation import require_execution
        require_execution(execution_context)  # Before runtime allocation or any graph import.
        from scripts.week7_runtime import RuntimeBundle
        scenario = next(s for s in design.dataset["scenarios"] if s["id"] == scenario_id)
        if scenario["execution_level"] != "G":
            raise NotImplementedError("this driver supports direct graph paths; API/adapter scenario paths are separate")
        config = scenario["configuration"]
        return cls(RuntimeBundle.from_design(design, scenario_id, arm), WorkflowConfig(
            mode=config["mode"], budget=config["budget"], store_enabled=config["store"] != "none",
            approval_enabled=config["approval_enabled"], historical_memory_enabled=config["historical_memory_enabled"],
            allowed_tools=config["allowed_tools"]), execution_context=execution_context)

    @classmethod
    def for_unit_fixture(cls, fixture: SyntheticWorkflowFixture) -> WorkflowDriver:
        if not isinstance(fixture, SyntheticWorkflowFixture) or not fixture.name.startswith("UNIT-"):
            raise ValueError("synthetic workflow tests require an explicit UNIT-* fixture")
        from scripts.week7_runtime import (ObservationLedger, ProviderScripts, ScriptedModel,
            RuntimeResources, RuntimeBundle, ControlledCorpus, ControlledWeb, ControlledRawSearch, ControlledCritic)
        observations = ObservationLedger(fixture.name, "unit")
        providers = ProviderScripts(fixture.scripts["providers"], fixture.fixtures, observations)
        bundle = RuntimeBundle(fixture.name, "unit", observations, ScriptedModel(fixture.scripts, observations),
            ControlledCorpus(providers), ControlledWeb(providers), ControlledRawSearch(providers),
            ControlledCritic(providers), RuntimeResources(observations))
        try:
            return cls(bundle, fixture.configuration, _unit_token=_UNIT_TOKEN)
        except BaseException:
            bundle.resources.close()
            raise

    def _build(self) -> None:
        with self._setup_step("import:src.config"):
            from src.config import AgentBudget
        with self._setup_step("import:src.domain.models"):
            from src.domain.models import RetrievalMode
        with self._setup_step("import:src.infrastructure.prompt_loader"):
            from src.infrastructure.prompt_loader import PromptLoader
        with self._setup_step("import:src.infrastructure.tool_gateway"):
            from src.infrastructure.tool_gateway import ToolGateway
        with self._setup_step("import:src.infrastructure.user_interaction"):
            from src.infrastructure.user_interaction import ConsoleUserInteraction
        with self._setup_step("construct:gateway"):
            self.gateway = _ObservedGateway(ToolGateway(search=self._search_dependency(), corpus=self.bundle.corpus), self.observations)
        with self._setup_step("construct:interaction"):
            self.interaction = _ObservedInteraction(ConsoleUserInteraction(interactive=True), self.observations)
        with self._setup_step("construct:store"):
            self.store = self._store_dependency()
        with self._setup_step("construct:checkpointer"):
            self.checkpointer = self.bundle.resources.checkpointer()
        with self._setup_step("configure:thread"):
            self.thread_id = self.bundle.resources.thread_id()
            self.config = {"configurable": {"thread_id": self.thread_id},
                           "recursion_limit": self.configuration.budget["graph_recursion_limit"], "callbacks": []}
        with self._setup_step("construct:graph"):
            with self._factory_observers() as graph_module:
                self.graph = graph_module.build_pipeline_graph(self._model(),
                    PromptLoader(path=self.worker.repository / "prompts/prompts.yml"), self.gateway,
                    mode=RetrievalMode(self.configuration.mode), interaction=self.interaction, store=self.store,
                    checkpointer=self.checkpointer, approval_enabled=self.configuration.approval_enabled,
                    budget=AgentBudget(**self.configuration.budget), critic=_ObservedCritic(self.bundle.critic),
                    allowed_tools=self.configuration.allowed_tools,
                    historical_memory_enabled=self.configuration.historical_memory_enabled)
        self.observations.record("graph_constructed", thread_id=self.thread_id, configuration=dataclasses.asdict(self.configuration))

    def _search_dependency(self) -> Any:
        return self.bundle.web

    def _store_dependency(self) -> Any:
        return self.bundle.resources.store() if self.configuration.store_enabled else None

    @contextmanager
    def _factory_observers(self) -> Any:
        with self._setup_step("import:src.infrastructure.pipeline.graph"):
            from src.infrastructure.pipeline import graph as graph_module
        factories = {"build_text_evidence_node": "text_evidence", "build_extract_claims_node": "extract_claims",
            "build_analyze_claim_node": "analyze_claim", "build_combine_verdicts_node": "combine_verdicts",
            "build_historical_memory_node": "historical_memory", "build_store_document_node": "save_verdict"}
        # Patch only factory references during serialized graph construction. All
        # originals are restored before invoke. Each returned wrapper closes over
        # its real node, so concurrent graph tasks require no global patch or lock.
        with _CONSTRUCTION_LOCK, ExitStack() as stack:
            for name, node_name in factories.items():
                original = getattr(graph_module, name)
                def factory(*args: Any, _original: Any = original, _name: str = node_name, **kwargs: Any) -> Any:
                    return self._observe_node(_name, _original(*args, **kwargs))
                stack.enter_context(patch.object(graph_module, name, factory))
            yield graph_module

    def _model(self) -> Any:
        return _ObservedModel(self.bundle.model, self.observations)

    def _observe_node(self, name: str, original: Any) -> Any:
        from scripts.week7_runtime import CallContext, call_scope
        from src.infrastructure.pipeline.nodes import FANOUT_CLAIM_ID, FANOUT_CLAIM_TEXT
        def observed(state: dict[str, Any]) -> dict[str, Any]:
            context = CallContext(self.bundle.scenario, self.bundle.arm,
                {"extract_claims": "extraction", "analyze_claim": "analysis", "combine_verdicts": "combination"}.get(name, name),
                state.get(FANOUT_CLAIM_ID) if name == "analyze_claim" else None,
                state.get(FANOUT_CLAIM_TEXT) if name == "analyze_claim" else None)
            task = {"pending": [], "attempts": []}
            token = _TASK_CALLS.set(task)
            try:
                with call_scope(context):
                    return self._execute_node(name, original, state, task)
            finally:
                _TASK_CALLS.reset(token)
        return observed

    def _execute_node(self, name: str, original: Any, state: Any, task: Any) -> Any:
        from langgraph.errors import GraphBubbleUp
        entry = self.observations.record("node_start", node=name, state=state)
        try:
            result = original(state)
        except BaseException as error:
            self.observations.record("node_interrupt" if isinstance(error, GraphBubbleUp) else "node_error",
                node=name, node_call=entry, error_type=type(error).__name__, message=str(error))
            raise
        self.observations.record("node_result", node=name, node_call=entry, delta=result)
        if name == "analyze_claim":
            for verdict in result.get("claim_verdicts", []):
                self.observations.record("workflow_tool_outcomes", claim_id=verdict.sub_claim.claim_id,
                                         outcomes=verdict.tool_calls)
                # The real loop logs processed calls in order, retaining original
                # names/arguments. Unprocessed tail requests remain attempts only.
                for index, outcome in enumerate(verdict.tool_calls):
                    attempted = task["attempts"][index] if index < len(task["attempts"]) else None
                    matched = (attempted is not None and attempted.name == outcome["name"]
                               and attempted.arguments == outcome["arguments"])
                    self.observations.record("workflow_tool_outcome", outcome=outcome,
                        tool_call_id=attempted.id if matched else None)
        return result

    def _check_execution(self) -> None:
        from scripts.week7_isolation import require_execution
        if not self._unit or self.bundle.scenario != self._unit_name:
            require_execution(self.execution_context)
        if self._closed:
            raise RuntimeError("workflow driver is closed")

    def _invoke(self, value: Any) -> dict[str, Any]:
        self._check_execution()
        self.observations.record("workflow_invoke", thread_id=self.thread_id, input=value)
        try:
            state = self.graph.invoke(value, config=copy.deepcopy(self.config))
        except BaseException as error:
            self.observations.record("workflow_exception", error_type=type(error).__name__, message=str(error))
            raise
        self.observations.record("workflow_output", state=state)
        self.last_capture = WorkflowCapture(state=state, observation_events=self.observations.events(),
            integrity_events=self.worker.ledger.snapshot()[self._integrity_start:],
            pending=bool(state.get("__interrupt__")), checkpoint_present=self.checkpointer.get_tuple(self.config) is not None)
        return state

    def invoke(self, text: str) -> dict[str, Any]:
        self._check_execution()
        if self._started:
            raise RuntimeError("use a fresh driver for another investigation")
        self._started = True
        from src.domain.models import RetrievalMode
        return self._invoke({"claim": text, "mode": RetrievalMode(self.configuration.mode),
                             "steps": 0, "trace": [], "claim_verdicts": []})

    def resume(self, answer: str) -> dict[str, Any]:
        self._check_execution()
        if self.last_capture is None or not self.last_capture.pending:
            raise RuntimeError("no approval interruption is pending")
        from langgraph.types import Command
        self.observations.record("workflow_resume", thread_id=self.thread_id, answer=answer)
        return self._invoke(Command(resume=answer))

    def require_integrity(self) -> None:
        if self.worker.ledger.snapshot()[self._integrity_start:]:
            from scripts.week7_runtime import ScriptError
            raise ScriptError("workflow harness integrity violations were observed; inspect independent ledgers")

    def capture_for_scoring(self, fixtures: dict[str, Any], **metadata: Any) -> Any:
        """Export actual observations only; this never invokes or resumes a graph."""
        from scripts.week7_scoring import capture_driver
        return capture_driver(self, fixtures, **metadata)

    def close(self) -> None:
        if not self._closed:
            self.bundle.resources.close()
            self._closed = True

    def __enter__(self) -> WorkflowDriver:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
