"""Specialized offline bindings; no execution or application startup on import.

Dataset entry points default to hard isolation; controlled execution requires
explicit verified worker context. UNIT-* fixtures are the separate synthetic
component-test interface. No scoring or evaluation runner lives here.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import hashlib
import selectors
import threading
from datetime import datetime, timedelta
from typing import Any

from scripts import week7_runtime as runtime
from scripts import week7_workflow as workflow


@dataclasses.dataclass(frozen=True)
class SpecializedOptions:
    path: str = "graph"
    request: dict[str, Any] | None = None
    answers: tuple[str, ...] = ()
    max_question_rounds: int = 20
    raw_search_mapper: bool = False
    save_fault: dict[str, Any] | None = None
    history_fixtures: tuple[dict[str, Any], ...] = ()
    simulated_reference_time: str | None = None


@dataclasses.dataclass(frozen=True)
class SyntheticSpecializedFixture:
    workflow: workflow.SyntheticWorkflowFixture
    options: SpecializedOptions


def _clock(value: str) -> datetime:
    now = datetime.fromisoformat(value)
    if now.utcoffset() is None:
        raise runtime.ScriptError("history fixture reference time must be timezone-aware")
    return now


def store_snapshot(store: Any) -> dict[str, Any]:
    """Read existing rows and tombstones; never run retention cleanup."""
    return {"investigations": [dict(row) for row in store._raw.execute(
        "SELECT * FROM investigations ORDER BY record_id").fetchall()],
        "tombstones": [dict(row) for row in store._raw.execute(
            "SELECT * FROM investigation_tombstones ORDER BY record_id").fetchall()]}


def seed_history(store: Any, fixture: dict[str, Any], observations: Any, now: datetime) -> None:
    from src.domain.models import Claim, Investigation, InvestigationStatus, RetrievalMode, Verdict, VerdictCategory
    records = {record["id"]: record for record in fixture["records"]}
    if len(records) != len(fixture["records"]) or fixture.get("kind") != "temporary_sqlite_seed":
        observations.fail("history_fixture", "invalid history seed definition")
    if _clock(fixture["simulated_reference_time"]) != now:
        observations.fail("history_fixture", "fixture and configured simulated dates disagree")
    context = runtime.CallContext(observations.scenario, observations.arm, "fixture_setup")
    with runtime.call_scope(context):
        for operation in fixture["setup_operations"]:
            record = records.get(operation["record_id"])
            if record is None:
                observations.fail("history_fixture", "setup operation references an unknown record")
            name = operation["operation"]
            observations.record("history_setup_operation", operation=operation)
            if name == "save":
                payload = record.get("verdict", fixture.get("default_seed_verdict"))
                if payload is None:
                    observations.fail("history_fixture", "seed verdict is not declared")
                created = now + timedelta(days=record["created_at_offset_days"])
                store.save(Investigation(id=record["id"], claim=Claim(record["claim_text"]),
                    status=InvestigationStatus.COMPLETED, steps_taken=0,
                    created_at=created, completed_at=created, mode=RetrievalMode.CORPUS_ONLY,
                    verdict=Verdict(category=VerdictCategory(payload["category"]),
                        confidence=payload.get("confidence"), explanation=payload["explanation"]),
                    memory_reuse_allowed=False))
                # Consent is granted exclusively by subsequent explicit operations.
            elif name == "set_memory_reuse_permission":
                result = store.set_memory_reuse_permission(record["id"], allowed=operation["allowed"])
                observations.record("history_setup_result", operation=name, result=result)
                if not result:
                    observations.fail("history_fixture", "consent operation did not find its seed row")
            elif name == "delete":
                result = store.delete(record["id"])
                observations.record("history_setup_result", operation=name, result=result)
                if not result:
                    observations.fail("history_fixture", "delete operation did not find its seed row")
            else:
                observations.fail("history_fixture", "unsupported history setup operation")


class FixedClockStore:
    """Inject only the lookup clock; use the real eligibility/ranking SQL."""

    def __init__(self, store: Any, now: datetime, observations: Any) -> None:
        self.store, self.now, self.observations = store, now, observations

    def __getattr__(self, name: str) -> Any:
        return getattr(self.store, name)

    def search_memory_cases(self, text: str, *, now: datetime | None = None) -> Any:
        entry = self.observations.record("history_lookup", query=text, simulated_reference_time=self.now)
        try:
            result = self.store.search_memory_cases(text, now=self.now)
        except Exception as error:
            self.observations.record("history_error", history_call=entry, error_type=type(error).__name__)
            raise
        self.observations.record("history_response", history_call=entry, matches=result)
        return result


class RealTavilyMapper:
    """The real mapper with its SDK transport injected; no live SDK constructor."""

    def __init__(self, raw_search: Any, observations: Any) -> None:
        from src.infrastructure.search_client import TavilySearchClient
        self.observations = observations
        self.original = object.__new__(TavilySearchClient)
        self.original._client = raw_search
        self.original._default_depth = "advanced"
        self.original._max_results = 5
        self.original._include_answer = "basic"

    def search(self, query: str, **options: Any) -> Any:
        entry = self.observations.record("mapper_call", query=query, options=options)
        try:
            result = self.original.search(query, **options)
        except Exception as error:
            partial = []
            tb = error.__traceback__
            while tb is not None:
                if tb.tb_frame.f_code is type(self.original).search.__code__:
                    partial = copy.deepcopy(tb.tb_frame.f_locals.get("mapped", []))
                tb = tb.tb_next
            self.observations.record("mapper_error", mapper_call=entry,
                error_type=type(error).__name__, message=str(error),
                partial_local_results=partial, usable_response_returned=False)
            raise  # Partial locals are observations, never returned as evidence.
        self.observations.record("mapper_response", mapper_call=entry, response=result,
                                 usable_response_returned=True)
        return result


class SpecializedGraphDriver(workflow.WorkflowDriver):
    def __init__(self, bundle: Any, configuration: Any, options: SpecializedOptions, **kwargs: Any) -> None:
        self.options = copy.deepcopy(options)
        self.history_before: dict[str, Any] | None = None
        self.history_after: dict[str, Any] | None = None
        super().__init__(bundle, configuration, **kwargs)

    def _search_dependency(self) -> Any:
        return RealTavilyMapper(self.bundle.raw_search, self.observations) if self.options.raw_search_mapper else super()._search_dependency()

    def _store_dependency(self) -> Any:
        store = super()._store_dependency()
        if self.options.history_fixtures:
            if store is None or self.options.simulated_reference_time is None:
                self.observations.fail("history_fixture", "history requires an owned store and explicit simulated clock")
            now = _clock(self.options.simulated_reference_time)
            for fixture in self.options.history_fixtures:
                seed_history(store, fixture, self.observations, now)
            self.history_before = store_snapshot(store)
            self.observations.record("history_rows_before", rows=self.history_before)
            return FixedClockStore(store, now, self.observations)
        return store

    def _record_history_after(self) -> None:
        if self.history_before is not None:
            self.history_after = store_snapshot(self.store)
            self.observations.record("history_rows_after", rows=self.history_after)

    def _invoke(self, value: Any) -> dict[str, Any]:
        state = super()._invoke(value)
        self._record_history_after()
        self.last_capture = dataclasses.replace(self.last_capture, observation_events=self.observations.events())
        return state

    def execute(self, text: str) -> dict[str, Any]:
        state = self.invoke(text)
        for answer in self.options.answers:
            if not self.last_capture.pending:
                self.observations.fail("interaction_script", "declared answer has no pending question")
            state = self.resume(answer)
        return state  # Missing answers leave a real, resumable pending session.


def checkpoint_fingerprint(saver: Any, thread_id: str) -> dict[str, Any]:
    storage = dict(saver.storage.get(thread_id, {}))
    writes = {key: value for key, value in saver.writes.items() if key[0] == thread_id}
    blobs = {key: value for key, value in saver.blobs.items() if key[0] == thread_id}
    # The saver tables contain serialized bytes/tuples and scalar keys; repr is
    # hashed solely to compare the same sentinel before/after, never evaluated.
    fingerprint = hashlib.sha256(repr((storage, writes, blobs)).encode("utf-8")).hexdigest()
    return {"tuple_present": saver.get_tuple({"configurable": {"thread_id": thread_id}}) is not None,
            "storage_entries": len(storage), "write_entries": len(writes),
            "blob_entries": len(blobs), "fingerprint": fingerprint}


class _AdapterGraphProxy:
    def __init__(self, original: Any, driver: Any) -> None:
        self.original, self.driver = original, driver

    def invoke(self, value: Any, config: dict[str, Any]) -> Any:
        driver = self.driver
        driver._check_execution()
        thread = config["configurable"]["thread_id"]
        driver.bundle.resources.register_thread(thread)
        driver.session_thread_ids.append(thread)
        driver.session_thread_id = thread
        driver.observations.record("adapter_graph_invoke", thread_id=thread, input=value)
        try:
            state = self.original.invoke(value, config)
        except BaseException as error:
            driver.observations.record("adapter_graph_exception", thread_id=thread, error_type=type(error).__name__)
            raise
        driver.last_state = state
        driver.observations.record("adapter_graph_output", thread_id=thread, state=state,
            checkpoint=checkpoint_fingerprint(driver.checkpointer, thread))
        return state


class _ScriptedOperator(workflow._ObservedInteraction):
    def __init__(self, original: Any, driver: Any) -> None:
        super().__init__(original, driver.observations)
        self.driver = driver
        self.answers = iter(driver.options.answers)

    def collect(self) -> str:
        try:
            answer = next(self.answers)
        except StopIteration:
            self.observations.fail("interaction_script", "scripted operator has no next answer")
        self.observations.record("approval_collected", answer=answer,
            thread_id=self.driver.session_thread_id,
            checkpoint=checkpoint_fingerprint(self.driver.checkpointer, self.driver.session_thread_id),
            stored_rows=self.driver.store.count() if self.driver.store is not None else 0)
        return answer


class AdapterDriver(SpecializedGraphDriver):
    def _build(self) -> None:
        from src.adapters.langchain_text_adapter import LangChainTextAdapter
        from src.config import AgentBudget
        from src.infrastructure.prompt_loader import PromptLoader
        from src.infrastructure.tool_gateway import ToolGateway
        from src.infrastructure.user_interaction import ConsoleUserInteraction
        self.gateway = workflow._ObservedGateway(ToolGateway(search=self._search_dependency(), corpus=self.bundle.corpus), self.observations)
        self.store = self._store_dependency()
        self.checkpointer = self.bundle.resources.checkpointer()
        self.session_thread_ids: list[str] = []
        self.session_thread_id: str | None = None
        self.last_state: dict[str, Any] | None = None
        self._adapter_ran = False
        self.interaction = _ScriptedOperator(ConsoleUserInteraction(interactive=True), self)
        self.sentinel_thread_id = self.bundle.resources.thread_id()
        from langgraph.checkpoint.base import empty_checkpoint
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"sentinel": "unrelated harness checkpoint"}
        checkpoint["channel_versions"] = {"sentinel": "1"}
        sentinel_config = self.checkpointer.put({"configurable": {
            "thread_id": self.sentinel_thread_id, "checkpoint_ns": ""}}, checkpoint,
            {"source": "input", "step": -1, "parents": {}}, {"sentinel": "1"})
        self.checkpointer.put_writes(sentinel_config, [("sentinel", "pending")], "sentinel-task")
        self.sentinel_before = checkpoint_fingerprint(self.checkpointer, self.sentinel_thread_id)
        self.observations.record("sentinel_checkpoint_created", thread_id=self.sentinel_thread_id, checkpoint=self.sentinel_before)
        self._original_delete = self.checkpointer.delete_thread
        def observed_delete(thread_id: str) -> None:
            self.observations.record("checkpoint_delete_requested", thread_id=thread_id,
                checkpoint=checkpoint_fingerprint(self.checkpointer, thread_id))
            self._original_delete(thread_id)
            self.observations.record("checkpoint_delete_completed", thread_id=thread_id,
                checkpoint=checkpoint_fingerprint(self.checkpointer, thread_id),
                sentinel=checkpoint_fingerprint(self.checkpointer, self.sentinel_thread_id))
        self.checkpointer.delete_thread = observed_delete
        with self._factory_observers():
            self.adapter = LangChainTextAdapter(llm=self._model(),
                prompts=PromptLoader(path=self.worker.repository / "prompts/prompts.yml"), tools=self.gateway,
                interaction=self.interaction, store=self.store, approval_enabled=self.configuration.approval_enabled,
                checkpointer=self.checkpointer, budget=AgentBudget(**self.configuration.budget),
                critic=workflow._ObservedCritic(self.bundle.critic), allowed_tools=self.configuration.allowed_tools,
                historical_memory_enabled=self.configuration.historical_memory_enabled)
        self.adapter.max_question_rounds = self.options.max_question_rounds
        self.adapter._graphs = {mode: _AdapterGraphProxy(graph, self) for mode, graph in self.adapter._graphs.items()}

    def execute(self, text: str) -> Any:
        self._check_execution()
        if self._adapter_ran:
            raise RuntimeError("use a fresh adapter driver for another investigation")
        self._adapter_ran = True
        from src.domain.models import RetrievalMode
        try:
            investigation = self.adapter.run(text, mode=RetrievalMode(self.configuration.mode))
        except BaseException as error:
            self.observations.record("adapter_exception", error_type=type(error).__name__,
                message=str(error), abandoned_session_ids=self.adapter.abandoned_session_ids)
            raise
        self._record_history_after()
        self.observations.record("adapter_output", investigation=investigation,
            session_thread_id=self.session_thread_id,
            checkpoint=checkpoint_fingerprint(self.checkpointer, self.session_thread_id),
            sentinel=checkpoint_fingerprint(self.checkpointer, self.sentinel_thread_id))
        return investigation

    def close(self) -> None:
        if hasattr(self, "_original_delete"):
            self.checkpointer.delete_thread = self._original_delete
        super().close()  # Harness disposal is separate from observed adapter cleanup.


class _NoDescriptorSelector(selectors.BaseSelector):
    """Polling scheduler for in-process ASGI tasks; no sockets or fd registration."""
    def register(self, *args: Any, **kwargs: Any) -> Any:
        runtime.active_worker().deny("network", "asgi_descriptor_registration")
    unregister = register
    modify = register
    def select(self, timeout: float | None = None) -> list[Any]:
        threading.Event().wait(0.005 if timeout is None else min(0.005, max(0, timeout)))
        return []
    def get_map(self) -> dict[Any, Any]:
        return {}
    def close(self) -> None:
        pass


class _InProcessLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        super().__init__(selector=_NoDescriptorSelector())
    def _make_self_pipe(self) -> None:
        self._ssock = self._csock = None
    def _close_self_pipe(self) -> None:
        pass
    def _write_to_self(self) -> None:
        pass  # Thread callbacks are picked up by the bounded polling selector.


class ApiDriver(SpecializedGraphDriver):
    def _build(self) -> None:
        if self.configuration.store_enabled or self.options.history_fixtures:
            self.observations.fail("api_configuration", "API boundary path requires recording storage, not database persistence")
        super()._build()
        self.worker.install_router_annotation()
        from fastapi import FastAPI
        from src.adapters.api.router import build_api_router
        from src.application.usecases.analyze_claim_usecase import AnalyzeClaimUseCase
        driver = self
        class WorkflowPort:
            def run(self, claim: str, *, mode: Any) -> Any:
                driver.observations.record("api_workflow_boundary", claim=claim, mode=mode)
                if mode.value != driver.configuration.mode:
                    driver.observations.fail("api_configuration", "request mode differs from explicitly configured graph")
                return driver.invoke(claim)["investigation"]
        actual_service = AnalyzeClaimUseCase(workflow=WorkflowPort())
        class Service:
            def execute(self, claim: str, *, mode: Any) -> Any:
                driver.observations.record("api_service_execute", claim=claim, mode=mode)
                try:
                    return actual_service.execute(claim, mode=mode)
                except BaseException as error:
                    driver.observations.record("api_service_error", error_type=type(error).__name__, message=str(error))
                    raise
        class RecordingStorage:
            def save(self, value: Any) -> None:
                driver.observations.record("api_storage_call", method="save")
                driver.observations.fail("api_storage", "unexpected API boundary storage call")
        class Facade:
            def service(self) -> Any:
                driver.observations.record("api_service_resolved")
                return Service()
            def store(self) -> Any:
                driver.observations.record("api_storage_resolved")
                return RecordingStorage()
        self.app = FastAPI()
        self.app.include_router(build_api_router(Facade()))

    def execute(self, request: dict[str, Any] | None = None) -> dict[str, Any]:
        self._check_execution()
        if getattr(self, "_request_ran", False):
            raise RuntimeError("use a fresh API driver for another request")
        self._request_ran = True
        request = copy.deepcopy(request if request is not None else self.options.request)
        if request is None or request["method"] != "POST" or request["path"] != "/api/v1/investigations":
            self.observations.fail("api_request", "unsupported in-process evaluation request")
        self.observations.record("http_request", request=request)
        async def invoke() -> Any:
            import httpx
            transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://week7.invalid", trust_env=False) as client:
                return await client.request(request["method"], request["path"], json=request["json"])
        with asyncio.Runner(loop_factory=_InProcessLoop) as runner:
            response = runner.run(invoke())
        result = {"status_code": response.status_code, "headers": dict(response.headers), "body": response.text}
        self.observations.record("http_response", response=result)
        return result


def _create(bundle: Any, config: Any, options: SpecializedOptions, *, unit: bool = False,
            execution_context: Any = None) -> Any:
    try:
        if options.path not in {"graph", "adapter", "api"}:
            bundle.observations.fail("specialized_configuration", "unsupported specialized path")
        if options.save_fault is not None:
            fault = options.save_fault
            if fault.get("method") != "InvestigationStore.save" or fault.get("before_delegating_to_store") is not True:
                bundle.observations.fail("specialized_configuration", "save fault must target the declared before-save boundary")
            bundle.resources._save_fault = copy.deepcopy(fault)
        cls = {"graph": SpecializedGraphDriver, "adapter": AdapterDriver, "api": ApiDriver}[options.path]
        return cls(bundle, config, options, _unit_token=workflow._UNIT_TOKEN if unit else None,
                   execution_context=execution_context)
    except BaseException:
        bundle.resources.close()
        raise


def for_unit_fixture(fixture: SyntheticSpecializedFixture) -> Any:
    if not isinstance(fixture, SyntheticSpecializedFixture) or not fixture.workflow.name.startswith("UNIT-"):
        raise ValueError("specialized unit paths require unrelated UNIT-* fixtures")
    source = fixture.workflow
    observations = runtime.ObservationLedger(source.name, "unit")
    providers = runtime.ProviderScripts(source.scripts["providers"], source.fixtures, observations)
    bundle = runtime.RuntimeBundle(source.name, "unit", observations, runtime.ScriptedModel(source.scripts, observations),
        runtime.ControlledCorpus(providers), runtime.ControlledWeb(providers), runtime.ControlledRawSearch(providers),
        runtime.ControlledCritic(providers), runtime.RuntimeResources(observations))
    return _create(bundle, source.configuration, fixture.options, unit=True)


def from_design(design: Any, scenario_id: str, arm: str, *, history_disabled_comparison: bool = False,
                execution_context: Any = None) -> Any:
    from scripts.week7_isolation import require_execution
    require_execution(execution_context)  # Before dataset access, fixture setup or API/mapper imports.
    from scripts.evaluate_week7 import EvaluationDesign
    if not isinstance(design, EvaluationDesign):
        raise runtime.ScriptError("load_design must validate documents before specialized preparation")
    scenario = next(s for s in design.dataset["scenarios"] if s["id"] == scenario_id)
    cfg = scenario["configuration"]
    if type(history_disabled_comparison) is not bool or (history_disabled_comparison and not cfg["historical_memory_enabled"]):
        raise runtime.ScriptError("history-disabled comparison requires an explicitly history-enabled source configuration")
    options = SpecializedOptions(
        path={"G": "graph", "D": "adapter", "B": "api"}[scenario["execution_level"]],
        request=scenario["input"] if scenario["execution_level"] == "B" else None,
        answers=tuple(scenario["scripted_responses"]["interaction"].get("answers", [])),
        max_question_rounds=cfg.get("max_question_rounds", 20),
        raw_search_mapper="search_adapter" in cfg,
        history_fixtures=tuple(design.dataset["fixtures"][ref] for ref in scenario["fixture_refs"]
            if design.dataset["fixtures"][ref]["kind"] == "temporary_sqlite_seed"),
        simulated_reference_time=cfg["simulated_reference_time"])
    config = workflow.WorkflowConfig(cfg["mode"], cfg["budget"],
        cfg["store"] in {"fresh_temporary_sqlite", "fresh_temporary_sqlite_with_failing_save_wrapper"},
        cfg["approval_enabled"], cfg["historical_memory_enabled"] and not history_disabled_comparison, cfg["allowed_tools"])
    return _create(runtime.RuntimeBundle.from_design(design, scenario_id, arm), config, options,
                   execution_context=execution_context)
