"""Strict offline components, not a workflow runner or an evaluation scorer.

Imports are inert and standard-library-only. Construction requires the Stage 2
worker bootstrap. Trusted future adapters must bind call_scope from real node
state; transcripts, evidence and expected verdicts never select a claim script.
"""

from __future__ import annotations

import copy
import dataclasses
import enum
import json
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Callable, Iterator


class ScriptError(RuntimeError):
    """A harness contract failed, independently of an expected provider outage."""


def active_worker() -> Any:
    from scripts import week7_isolation
    worker = week7_isolation._ACTIVE
    if worker is None:
        raise ScriptError("runtime construction requires isolation bootstrap first")
    return worker


def snapshot(value: Any) -> Any:
    """Lossless JSON-shaped observations of existing port records."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return snapshot(dataclasses.asdict(value))
    if isinstance(value, enum.Enum):
        return snapshot(value.value)
    if isinstance(value, datetime):
        return value.isoformat()
    if callable(getattr(value, "model_dump", None)):
        return snapshot(value.model_dump(mode="python"))
    if type(value) is dict:
        return {key: snapshot(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [snapshot(child) for child in value]
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise ScriptError(f"unsupported observation type: {type(value).__name__}")


@dataclasses.dataclass(frozen=True)
class CallContext:
    scenario: str
    arm: str
    stage: str
    claim_id: str | None = None
    claim_text: str | None = None
    phase: str = "loop"
    tool_call_id: str | None = None
    arguments: dict[str, Any] | None = None


_CONTEXT: ContextVar[CallContext | None] = ContextVar("week7_call_context", default=None)
_MODEL_CALL: ContextVar[int | None] = ContextVar("week7_model_call", default=None)


@contextmanager
def call_scope(context: CallContext) -> Iterator[None]:
    """Explicit trusted routing; callers must set this inside each parallel task."""
    token = _CONTEXT.set(copy.deepcopy(context))
    try:
        yield
    finally:
        _CONTEXT.reset(token)


_OBSERVATION_SINK: ContextVar[Any] = ContextVar("week7_observation_sink", default=None)


@contextmanager
def observation_sink(emit: Callable[[dict[str, Any]], None]) -> Iterator[None]:
    """Bind a supervisor pipe before construction; each ledger retains its sink."""
    token = _OBSERVATION_SINK.set(emit)
    try:
        yield
    finally:
        _OBSERVATION_SINK.reset(token)


class ObservationLedger:
    """Thread-safe records outside workflow state; no expected outcomes are read."""

    def __init__(self, scenario: str, arm: str,
                 emit: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.worker = active_worker()
        self.scenario, self.arm = scenario, arm
        self._events: list[dict[str, Any]] = []
        self._lock = threading.RLock()
        self._emit = emit if emit is not None else _OBSERVATION_SINK.get()

    def record(self, event: str, **payload: Any) -> int:
        context = _CONTEXT.get()
        with self._lock:
            sequence = len(self._events) + 1
            try:
                entry = {"sequence": sequence, "event": event, "scenario": self.scenario,
                    "arm": self.arm, "monotonic_ns": time.perf_counter_ns(),
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "context": snapshot(context), "model_call_context": _MODEL_CALL.get(),
                    "data": snapshot(payload)}
            except Exception as error:
                self.worker.ledger.record("harness", "observation_serialization_failed", type(error).__name__)
                raise ScriptError("observation serialization failed") from error
            self._events.append(entry)
            if self._emit is not None:
                try:
                    self._emit(copy.deepcopy(entry))
                except Exception as error:
                    self.worker.ledger.record("harness", "observation_sink_failed", type(error).__name__)
                    raise ScriptError("observation sink failed") from error
            return sequence

    def events(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            return tuple(copy.deepcopy(self._events))

    def fail(self, operation: str, message: str) -> None:
        self.record("harness_error", operation=operation, message=message)
        self.worker.ledger.record("harness", operation)
        raise ScriptError(message)

    def context(self, operation: str, stages: set[str] | None = None) -> CallContext:
        context = _CONTEXT.get()
        if context is None or (context.scenario, context.arm) != (self.scenario, self.arm):
            self.fail(operation, "missing or mismatched scenario/arm routing context")
        if stages is not None and context.stage not in stages:
            self.fail(operation, f"unsupported model stage {context.stage!r}")
        return context


def injected_fault(spec: dict[str, Any], observations: ObservationLedger) -> None:
    # No import, eval, exception-name lookup, or fallback driven by dataset text.
    classes = {"RuntimeError": RuntimeError, "TimeoutError": TimeoutError, "OSError": OSError}
    if spec.get("type") not in classes or type(spec.get("message")) is not str:
        observations.fail("fault_definition", "unsupported injected fault")
    raise classes[spec["type"]](spec["message"])


def _last_tool_error(messages: list[Any]) -> bool:
    for message in reversed(messages):
        role = message.get("role") if isinstance(message, dict) else message.role
        content = message.get("content", "") if isinstance(message, dict) else message.content
        if role == "tool":
            try:
                payload = json.loads(content)
            except (ValueError, TypeError):
                return False
            return type(payload) is dict and "error" in payload
    return False


class ScriptedModel:
    """Structural LLMPort implementation; each claim/phase owns its cursor."""

    model = "week7-strict-scripted"

    def __init__(self, scripts: dict[str, Any], observations: ObservationLedger) -> None:
        active_worker()
        self.scripts = copy.deepcopy(scripts)
        self.observations = observations
        self._lock = threading.RLock()
        self._cursors: dict[tuple[Any, ...], int] = {}
        self._identities: dict[str, str] = {}
        self._agents = {agent["claim_text"]: agent for agent in self.scripts["agents"]}
        if len(self._agents) != len(self.scripts["agents"]):
            observations.fail("model_definition", "ambiguous claim-keyed model scripts")

    def _take(self, context: CallContext, phase: str, count: int | None) -> int:
        key = (context.scenario, context.arm, context.stage, context.claim_id, phase)
        with self._lock:
            if context.claim_id is not None:
                previous = self._identities.setdefault(context.claim_id, context.claim_text)
                if previous != context.claim_text:
                    self.observations.fail("model_routing", "claim ID reused with different text")
            index = self._cursors.get(key, 0)
            if count is not None and index >= count:
                self.observations.fail("unexpected_model_call", f"script exhausted for {phase}")
            self._cursors[key] = index + 1
            return index

    def _call(self, method: str, messages: list[Any], build: Callable[[CallContext], Any],
              **options: Any) -> Any:
        call = self.observations.record("model_call", method=method, messages=messages, options=options)
        token = _MODEL_CALL.set(call)
        try:
            context = self.observations.context("model_routing", {"extraction", "analysis", "combination", "critic"})
            result = build(context)
        except Exception as error:
            self.observations.record("model_error", model_call=call,
                error_type=type(error).__name__, message=str(error), harness_error=isinstance(error, ScriptError))
            raise
        finally:
            _MODEL_CALL.reset(token)
        self.observations.record("model_response", model_call=call, response=result)
        return result

    def _structured(self, context: CallContext, method: str) -> dict[str, Any]:
        if context.stage not in {"extraction", "combination"}:
            self.observations.fail("unexpected_model_call", "stage has no one-shot structured/text script")
        if context.phase != "loop" or context.claim_id is not None:
            self.observations.fail("model_routing", "one-shot stage must have document scope and default phase")
        stage = self.scripts.get(context.stage, {})
        definition = stage.get(method)
        if definition is None or stage.get("not_called"):
            self.observations.fail("unexpected_model_call", f"no {context.stage}.{method} script")
        self._take(context, method, 1)
        if "raises" in definition:
            self.observations.record("injected_fault", boundary=f"{context.stage}.{method}", fault=definition["raises"])
            injected_fault(definition["raises"], self.observations)
        if "response" not in definition:
            self.observations.fail("model_definition", "response absent from model script")
        return copy.deepcopy(definition["response"])

    def complete_structured(self, messages: list[Any], response_model: type[Any], *,
                            temperature: float | None = None) -> Any:
        def build(context: CallContext) -> Any:
            if context.stage == "critic":
                if context.arguments is None:
                    self.observations.fail("model_routing", "critic model stage requires actual review arguments")
                self._take(context, "critic", 1)
                payload = ProviderScripts(self.scripts["providers"], {}, self.observations).deliver(
                    "critic", context.arguments)
            else:
                payload = self._structured(context, "complete_structured")
            validator = getattr(response_model, "model_validate", None)
            if validator is None:
                self.observations.fail("model_schema", "response_model must expose model_validate")
            try:
                result = validator(payload)
            except Exception as error:
                self.observations.fail("model_schema", f"scripted response does not satisfy {response_model.__name__}: {type(error).__name__}")
            # Observe the raw payload separately; never fabricate a different model answer.
            self.observations.record("structured_payload", payload=payload, response_model=response_model.__name__)
            return result
        # Pydantic values need a JSON-shaped observation, unlike dataclass tool turns.
        return self._call("complete_structured", messages, build,
                          response_model=response_model.__name__, temperature=temperature)

    def complete_text(self, messages: list[Any], *, temperature: float | None = None,
                      max_tokens: int | None = None) -> str:
        def build(context: CallContext) -> str:
            payload = self._structured(context, "complete_text")
            if not isinstance(payload, str):
                self.observations.fail("model_definition", "text response must be a string")
            return payload
        return self._call("complete_text", messages, build, temperature=temperature, max_tokens=max_tokens)

    def complete_with_tools(self, messages: list[Any], *, tools: list[Any],
                            temperature: float | None = None, max_tokens: int | None = None) -> Any:
        def build(context: CallContext) -> Any:
            if context.stage != "analysis" or not context.claim_id or context.claim_text not in self._agents:
                self.observations.fail("model_routing", "analysis needs an exact declared claim identity")
            agent = self._agents[context.claim_text]
            phase = context.phase
            if phase not in {"loop", "budget_finalization", "tool_error"}:
                self.observations.fail("model_routing", "unsupported analysis phase")
            has_error = _last_tool_error(messages)
            if phase == "tool_error" and not has_error:
                self.observations.fail("model_routing", "tool_error phase requires an observed tool error")
            if has_error and "on_tool_error" in agent and (
                    phase != "budget_finalization" or "on_budget_finalization" not in agent):
                phase = "tool_error"
            if phase == "loop":
                repeat = agent.get("on_additional_loop_turn")
                index = self._take(context, phase, None if repeat else len(agent["turns"]))
                if index < len(agent["turns"]):
                    payload = copy.deepcopy(agent["turns"][index])
                else:
                    payload = self._template(repeat["response_template"], index + 1)
                    payload.setdefault("content", "")
            else:
                definition = agent.get("on_" + phase)
                if definition is None:
                    self.observations.fail("unexpected_model_call", f"no {phase} branch")
                self._take(context, phase, 1)
                payload = copy.deepcopy(definition)
            self.observations.record("script_selected", stage="analysis", selected_phase=phase,
                                      claim_id=context.claim_id)
            from src.application.agent import ModelTurn, ToolCall
            result = ModelTurn(content=payload["content"], tool_calls=[
                ToolCall(id=call["id"], name=call["name"], arguments=copy.deepcopy(call["arguments"]))
                for call in payload["tool_calls"]])
            for call in result.tool_calls:
                self.observations.record("tool_attempt", tool_call=call,
                    offered_tool_names=[tool.name for tool in tools], selected_phase=phase)
            return result
        return self._call("complete_with_tools", messages, build,
                          offered_tools=tools, temperature=temperature, max_tokens=max_tokens)

    def _template(self, value: Any, turn: int) -> Any:
        if isinstance(value, str):
            text = value.replace("{turn}", str(turn))
            if "{" in text or "}" in text:
                self.observations.fail("model_definition", "unsupported template placeholder")
            return text
        if isinstance(value, list):
            return [self._template(item, turn) for item in value]
        if isinstance(value, dict):
            return {key: self._template(item, turn) for key, item in value.items()}
        self.observations.fail("model_definition", "unsupported response template value")


class FixtureResolver:
    def __init__(self, fixtures: dict[str, Any], observations: ObservationLedger) -> None:
        self._fixtures = copy.deepcopy(fixtures)
        self.observations = observations

    def get(self, name: str) -> dict[str, Any]:
        if name not in self._fixtures:
            self.observations.fail("fixture_resolution", f"unresolved fixture {name}")
        return copy.deepcopy(self._fixtures[name])

    def deliver(self, name: str, tool: str, index: int | None = None) -> Any:
        fixture = self.get(name)
        if fixture["kind"] == "injected_exception":
            self.observations.record("injected_fault", boundary=tool, fixture_ref=name)
            injected_fault(fixture, self.observations)
        if tool == "query_corpus":
            if fixture["kind"] == "bounded_repeated_hits" and type(index) is int:
                responses = fixture["responses"]
                if not 0 <= index < len(responses):
                    self.observations.fail("fixture_resolution", "fixture response index out of bounds")
                return [responses[index]]
            if "corpus_hit" in fixture:
                return [fixture["corpus_hit"]]
        elif tool == "query_web" and "web_response" in fixture:
            return fixture["web_response"]
        elif tool == "raw_web_sdk" and fixture["kind"] == "raw_sdk_response":
            return fixture["response"]  # No filtering, repair, or domain conversion.
        self.observations.fail("fixture_resolution", f"fixture {name} cannot supply {tool}; use the declared raw SDK boundary for malformed data")


class ProviderScripts:
    def __init__(self, definitions: list[dict[str, Any]], fixtures: dict[str, Any],
                 observations: ObservationLedger) -> None:
        active_worker()
        self.observations = observations
        self.resolver = FixtureResolver(fixtures, observations)
        self.definitions: dict[tuple[str, str], dict[str, Any]] = {}
        for definition in copy.deepcopy(definitions):
            key = self._key(definition["tool"], definition["match"]["arguments"])
            previous = self.definitions.setdefault(key, definition)
            if previous != definition:
                observations.fail("provider_definition", "conflicting responses for identical tool arguments")

    @staticmethod
    def _key(tool: str, arguments: dict[str, Any]) -> tuple[str, str]:
        return tool, json.dumps(arguments, sort_keys=True, ensure_ascii=True)

    def deliver(self, tool: str, arguments: dict[str, Any], *, raw: bool = False,
                **options: Any) -> Any:
        call = self.observations.record("provider_execution", tool=tool, arguments=arguments,
                                        options=options, raw_sdk_boundary=raw)
        try:
            self.observations.context("provider_routing")
            definition = self.definitions.get(self._key(tool, arguments))
            if definition is None:
                self.observations.fail("unexpected_provider_call", f"no exact {tool} provider script")
            if "response" in definition:
                result = copy.deepcopy(definition["response"])
            else:
                boundary = "raw_web_sdk" if raw else tool
                payloads = [self.resolver.deliver(ref, boundary, definition.get("response_index"))
                            for ref in definition["fixture_refs"]]
                if tool == "query_corpus":
                    result = [hit for payload in payloads for hit in payload]
                elif len(payloads) == 1:
                    result = payloads[0]
                else:
                    self.observations.fail("provider_definition", "ambiguous multi-fixture response")
        except Exception as error:
            self.observations.record("provider_error", provider_call=call, tool=tool,
                error_type=type(error).__name__, message=str(error), harness_error=isinstance(error, ScriptError))
            raise
        self.observations.record("provider_response", provider_call=call, tool=tool, response=result,
                                 fixture_refs=definition.get("fixture_refs", []))
        return copy.deepcopy(result)


class ControlledCorpus:
    def __init__(self, scripts: ProviderScripts) -> None:
        self.scripts = scripts

    def search(self, query: str, *, top_k: int = 5) -> list[dict[str, Any]]:
        return self.scripts.deliver("query_corpus", {"query": query}, top_k=top_k)


class ControlledWeb:
    def __init__(self, scripts: ProviderScripts) -> None:
        self.scripts = scripts

    def search(self, query: str, *, search_depth: str = "advanced", max_results: int = 5,
               include_answer: bool | str = "basic") -> Any:
        from src.domain.models import WebSearchResponse, WebSearchResult
        payload = self.scripts.deliver("query_web", {"query": query}, search_depth=search_depth,
                                       max_results=max_results, include_answer=include_answer)
        return WebSearchResponse(query=query, answer=payload["answer"],
                                 results=[WebSearchResult(**hit) for hit in payload["results"]])


class ControlledRawSearch:
    """Only an SDK transport double. The real Tavily mapper is not replaced here."""

    def __init__(self, scripts: ProviderScripts) -> None:
        self.scripts = scripts

    def search(self, query: str, **options: Any) -> Any:
        return self.scripts.deliver("query_web", {"query": query}, raw=True, **options)


class ControlledCritic:
    def __init__(self, scripts: ProviderScripts) -> None:
        self.scripts = scripts

    def review(self, claim: str, reasoning: str, evidence_summary: str) -> Any:
        from src.infrastructure.pipeline.agent_tools import CriticReport
        payload = self.scripts.deliver("critic", {"claim": claim, "reasoning": reasoning},
                                       evidence_summary=evidence_summary)
        return CriticReport(**payload)


def observe_tool_handler(call: Any, handler: Callable[[], Any], observations: ObservationLedger) -> Any:
    """Optional transparent wrapper; application authorization stays authoritative."""
    entry = observations.record("tool_dispatch", tool_call=call)
    try:
        context = _CONTEXT.get()
        if context is None:
            result = handler()
        else:
            with call_scope(dataclasses.replace(context, tool_call_id=call.id)):
                result = handler()
    except Exception as error:
        observations.record("tool_result", dispatch=entry,
            status="blocked" if isinstance(error, PermissionError) else "failed",
            error_type=type(error).__name__, message=str(error))
        raise
    observations.record("tool_result", dispatch=entry, status="returned", payload=result)
    return result


class RuntimeResources:
    """Per-arm resource envelope, with lazy real store/checkpointer factories.

    No history seeding, approval driving or graph execution occurs here. Teardown
    is harness resource disposal, never evidence of application session cleanup.
    """

    def __init__(self, observations: ObservationLedger,
                 checkpoint_factory: Callable[[], Any] | None = None,
                 save_fault: dict[str, Any] | None = None) -> None:
        self.worker = active_worker()
        self.observations = observations
        self.database = self.worker.database_path(f"runtime-{uuid.uuid4().hex}.sqlite3")
        self._checkpoint_factory = checkpoint_factory
        self._save_fault = copy.deepcopy(save_fault)
        self._checkpointer: Any = None
        self._store: Any = None
        self._threads: set[str] = set()
        self.closed = False

    def _open(self) -> None:
        if self.closed:
            self.observations.fail("resource_lifecycle", "resource envelope is closed")

    def store(self) -> Any:
        self._open()
        if self._store is None:
            from src.infrastructure.investigation_store import SqliteInvestigationStore
            self._store = SqliteInvestigationStore(str(self.database))
            self._store.open()
            self.observations.record("resource_prepared", resource="temporary_sqlite", initial_row_count=self._store.count())
        return StoreObserver(self._store, self.observations, self._save_fault)

    def checkpointer(self) -> Any:
        self._open()
        if self._checkpointer is None:
            try:
                if self._checkpoint_factory is None:
                    from src.infrastructure.checkpointer import build_checkpointer
                    self._checkpointer = build_checkpointer()
                else:
                    self._checkpointer = self._checkpoint_factory()
            except Exception as error:
                self.observations.record("resource_error", resource="checkpointer", error_type=type(error).__name__)
                raise  # Never substitute a fake saver if dependency guards refuse it.
            self.observations.record("resource_prepared", resource="in_memory_checkpointer")
        return self._checkpointer

    def thread_id(self) -> str:
        self._open()
        value = uuid.uuid4().hex
        self._threads.add(value)
        return value

    def register_thread(self, value: str) -> None:
        """Record a thread allocated by the real adapter for owned teardown."""
        self._open()
        if not isinstance(value, str) or not value:
            self.observations.fail("resource_lifecycle", "invalid adapter thread ID")
        self._threads.add(value)

    def close(self) -> None:
        if self.closed:
            return
        if self._store is not None:
            self._store.close()
        if self._checkpointer is not None:
            for thread in self._threads:
                self._checkpointer.delete_thread(thread)
        self.worker.release_database(self.database)
        self.closed = True
        self.observations.record("resource_disposed", resource="arm_envelope", harness_teardown=True)

    def __enter__(self) -> RuntimeResources:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


class StoreObserver:
    """Transparent store delegate, optionally injecting the declared save fault."""

    def __init__(self, store: Any, observations: ObservationLedger,
                 fault: dict[str, Any] | None = None) -> None:
        self.store, self.observations, self.fault = store, observations, fault

    def __getattr__(self, name: str) -> Any:
        return getattr(self.store, name)

    def save(self, investigation: Any) -> Any:
        entry = self.observations.record("storage_save", investigation=investigation)
        try:
            if self.fault is not None:
                self.observations.record("injected_fault", boundary="InvestigationStore.save")
                injected_fault(self.fault, self.observations)
            result = self.store.save(investigation)
        except Exception as error:
            self.observations.record("storage_error", storage_call=entry,
                                     error_type=type(error).__name__, message=str(error))
            raise
        self.observations.record("storage_response", storage_call=entry, result=result)
        return result


@dataclasses.dataclass
class RuntimeBundle:
    scenario: str
    arm: str
    observations: ObservationLedger
    model: ScriptedModel
    corpus: ControlledCorpus
    web: ControlledWeb
    raw_search: ControlledRawSearch
    critic: ControlledCritic
    resources: RuntimeResources

    @classmethod
    def from_design(cls, design: Any, scenario_id: str, arm: str) -> RuntimeBundle:
        # Accept only a loader-validated design object. Never consume expected,
        # assertions, baseline results or desired verdicts to manufacture output.
        from scripts.evaluate_week7 import EvaluationDesign
        if not isinstance(design, EvaluationDesign):
            raise ScriptError("load_design must validate documents before runtime preparation")
        scenario = next((s for s in design.dataset["scenarios"] if s["id"] == scenario_id), None)
        if scenario is None or not arm:
            raise ScriptError("unknown scenario or empty execution arm")
        observations = ObservationLedger(scenario_id, arm)
        scripts = scenario["scripted_responses"]
        providers = ProviderScripts(scripts["providers"], design.dataset["fixtures"], observations)
        save_faults = [design.dataset["fixtures"][fault["fixture_ref"]]
                       for fault in scenario["injected_faults"] if fault["stage"] == "InvestigationStore.save"]
        if len(save_faults) > 1:
            observations.fail("resource_definition", "ambiguous storage faults")
        return cls(scenario_id, arm, observations, ScriptedModel(scripts, observations),
            ControlledCorpus(providers), ControlledWeb(providers), ControlledRawSearch(providers),
            ControlledCritic(providers), RuntimeResources(observations,
                save_fault=save_faults[0] if save_faults else None))
