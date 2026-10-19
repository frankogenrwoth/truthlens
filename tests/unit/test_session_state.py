"""Offline Task 23 regressions; case-history retrieval is disabled here."""

from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, current_thread
from typing import Any
from unittest.mock import patch

from langgraph.types import Command

from src.adapters.langchain_text_adapter import LangChainTextAdapter
from src.application.agent import ModelTurn
from src.domain.interaction import Answer
from src.domain.models import ClaimAnalysis, RetrievalMode
from src.infrastructure.checkpointer import build_checkpointer
from src.infrastructure.investigation_store import SqliteInvestigationStore
from src.infrastructure.llm_client import MockLLMClient
from src.infrastructure.pipeline.graph import build_pipeline_graph
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway
from src.infrastructure.user_interaction import ConsoleUserInteraction, NonInteractiveUserInteraction


CLAIMS = [
    {"text": "Kampala is the capital of Uganda", "entities": ["Kampala", "Uganda"],
     "source_span": "Kampala is the capital of Uganda.", "search_hints": ["Uganda capital"]},
    {"text": "The Nile flows north", "entities": ["Nile"], "search_hints": ["Nile direction"]},
]
TEXT = ". ".join(claim["text"] for claim in CLAIMS)
PROMPTS = PromptLoader()


class _LLM(MockLLMClient):
    def __init__(self, claims: list[dict[str, Any]]) -> None:
        super().__init__(
            model="mock", prompts=PROMPTS,
            structured={"claim_extractor": {"claims": claims},
                        "verdict_combiner": {"summary": "Synthetic test assessment."}},
            script=[(f'"{claim["text"]}"', ModelTurn(content=(
                '{"category":"unverified","assessment":"No evidence requested."}'
            ))) for claim in claims],
        )
        self.structured_types: list[str] = []

    def complete_structured(self, messages: Any, response_model: Any, **kwargs: Any) -> Any:
        self.structured_types.append(response_model.__name__)
        return super().complete_structured(messages, response_model, **kwargs)


class _Store:
    def __init__(self, *, fail: bool = False) -> None:
        self.saved: list[Any] = []
        self.fail = fail

    def save(self, investigation: Any) -> str:
        if self.fail:
            raise RuntimeError("synthetic storage failure")
        self.saved.append(investigation)
        return investigation.id


class _Operator(ConsoleUserInteraction):
    def __init__(self, *answers: str) -> None:
        super().__init__(interactive=True)
        self.answers = iter(answers)

    def present(self, payload: Any) -> None:
        pass

    def collect(self) -> str:
        return next(self.answers)


class _Approved(NonInteractiveUserInteraction):
    """Explicit typed approval for persistence fixtures, rather than a default."""

    def ask(self, question: Any) -> Answer:
        return Answer(question.id, "yes", True)


class _NoRetrieval:
    def search(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("These session fixtures never request retrieval")


def _graph(*, saver: Any = None, store: Any = None, interaction: Any = None,
           llm: Any = None) -> Any:
    return build_pipeline_graph(
        llm or _LLM(CLAIMS), PROMPTS,
        ToolGateway(search=_NoRetrieval(), corpus=_NoRetrieval()),
        interaction=interaction or NonInteractiveUserInteraction(),
        store=store, checkpointer=saver, historical_memory_enabled=False,
    )


def _adapter(*, saver: Any = None, store: Any = None, interaction: Any = None,
             llm: Any = None) -> LangChainTextAdapter:
    return LangChainTextAdapter(
        llm=llm or _LLM(CLAIMS), prompts=PROMPTS,
        tools=ToolGateway(search=_NoRetrieval(), corpus=_NoRetrieval()),
        interaction=interaction, store=store, checkpointer=saver,
        approval_enabled=True, historical_memory_enabled=False,
    )


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _initial() -> dict[str, Any]:
    return {"text": TEXT, "claim": TEXT, "mode": RetrievalMode.CORPUS_ONLY}


class EntityAndReducerStateTest(unittest.TestCase):
    def test_entities_survive_fanout_verdict_aggregate_and_sqlite_in_all_modes(self) -> None:
        expected = [claim["entities"] for claim in CLAIMS]
        for mode in RetrievalMode:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                store = SqliteInvestigationStore(Path(directory) / "isolated.db")
                try:
                    state = _graph(store=store, interaction=_Approved()).invoke({**_initial(), "mode": mode})
                    self.assertEqual([c.entities for c in state["sub_claims"]], expected)
                    self.assertEqual([v.sub_claim.entities for v in state["claim_verdicts"]], expected)
                    investigation = state["investigation"]
                    self.assertEqual([c.entities for c in investigation.sub_claims], expected)
                    self.assertEqual([c.search_hints for c in investigation.sub_claims],
                                     [claim["search_hints"] for claim in CLAIMS])
                    store.close()
                    loaded = store.get(investigation.id)
                    self.assertEqual(loaded, investigation)
                    self.assertEqual([v.sub_claim.entities for v in loaded.claim_verdicts], expected)
                finally:
                    store.close()

    def test_combiner_keeps_reduced_results_without_duplicate_appends(self) -> None:
        state = _graph().invoke(_initial())
        self.assertEqual(len(state["claim_verdicts"]), 2)
        self.assertEqual(len(state["investigation"].claim_verdicts), 2)
        self.assertEqual(state["steps"], 5)
        self.assertEqual(len(state["trace"]), 5)
        self.assertEqual(state["claim_verdicts"][0].verdict.explanation, "")
        self.assertTrue(state["investigation"].claim_verdicts[0].verdict.explanation)

    def test_optional_analysis_is_passthrough_without_an_extra_model_call(self) -> None:
        supplied = ClaimAnalysis(claim_summary="Caller supplied", entities=["Kampala"])
        for extra in ({}, {"analysis": None}, {"analysis": supplied}):
            with self.subTest(extra=extra):
                llm = _LLM(CLAIMS)
                state = _graph(llm=llm).invoke({**_initial(), **extra})
                self.assertEqual(state["investigation"].analysis, extra.get("analysis"))
                self.assertEqual(llm.structured_types, ["ClaimExtractionModel", "SummaryModel"])


class SessionLifecycleTest(unittest.TestCase):
    def assert_thread_deleted(self, saver: Any, thread_id: str) -> None:
        # Inspect all three stores, without get_tuple recreating empty defaultdict keys.
        self.assertNotIn(thread_id, saver.storage)
        self.assertFalse(any(key[0] == thread_id for key in saver.writes))
        self.assertFalse(any(key[0] == thread_id for key in saver.blobs))

    def test_completed_adapter_run_releases_only_its_thread(self) -> None:
        saver = build_checkpointer()
        external_graph = _graph(saver=saver)
        external_graph.invoke(_initial(), _config("caller-owned"))
        adapter = _adapter(saver=saver)
        with patch.object(saver, "delete_thread", wraps=saver.delete_thread) as deleted:
            first = adapter.run(TEXT)
            second = adapter.run(TEXT)
        ids = [call.args[0] for call in deleted.call_args_list]
        self.assertEqual(len(ids), 2)
        self.assertNotEqual(ids[0], ids[1])
        self.assertNotEqual(first.id, second.id)
        for thread_id in ids:
            self.assert_thread_deleted(saver, thread_id)
        self.assertIsNotNone(saver.get_tuple(_config("caller-owned")))
        self.assertEqual(adapter.abandoned_session_ids, ())

    def test_final_allowed_approval_round_returns_and_cleans_up(self) -> None:
        for answers in (("y",), ("n",), ("maybe", "y")):
            with self.subTest(answers=answers):
                saver, store = build_checkpointer(), _Store()
                adapter = _adapter(saver=saver, store=store, interaction=_Operator(*answers))
                adapter.max_question_rounds = len(answers)
                investigation = adapter.run(TEXT)
                self.assertIsNotNone(investigation.verdict)
                self.assertEqual(len(store.saved), int(answers[-1] == "y"))
                self.assertEqual(dict(saver.storage), {})
                self.assertEqual(dict(saver.writes), {})
                self.assertEqual(saver.blobs, {})

    def test_no_questions_can_complete_with_zero_interaction_rounds(self) -> None:
        saver = build_checkpointer()
        adapter = _adapter(saver=saver)
        adapter.max_question_rounds = 0
        self.assertIsNotNone(adapter.run(TEXT).verdict)
        self.assertEqual(dict(saver.storage), {})

    def test_storage_failure_is_terminal_and_releases_checkpoints(self) -> None:
        saver, store = build_checkpointer(), _Store(fail=True)
        with patch.object(store, "save", wraps=store.save) as attempted:
            result = _adapter(saver=saver, store=store, interaction=_Approved()).run(TEXT)
        attempted.assert_called_once()
        self.assertIsNotNone(result.verdict)
        self.assertEqual(dict(saver.storage), {})

    def test_round_limit_preserves_pending_state_until_explicit_abandonment(self) -> None:
        saver, store = build_checkpointer(), _Store()
        adapter = _adapter(saver=saver, store=store, interaction=_Operator("maybe"))
        adapter.max_question_rounds = 1
        with self.assertRaisesRegex(RuntimeError, "did not settle") as raised:
            adapter.run(TEXT)
        thread_id, = adapter.abandoned_session_ids
        self.assertIn(thread_id, " ".join(raised.exception.__notes__))
        graph = adapter._graphs[RetrievalMode.GROUNDED]
        self.assertTrue(graph.get_state(_config(thread_id)).interrupts)
        self.assertEqual(store.saved, [])
        self.assertTrue(adapter.abandon_session(thread_id))
        self.assert_thread_deleted(saver, thread_id)
        self.assertFalse(adapter.abandon_session(thread_id))
        self.assertEqual(adapter.abandoned_session_ids, ())

    def test_stopped_driver_can_resume_with_the_same_thread_before_discard(self) -> None:
        saver, store = build_checkpointer(), _Store()
        adapter = _adapter(saver=saver, store=store, interaction=_Operator("maybe"))
        adapter.max_question_rounds = 1
        with self.assertRaises(RuntimeError):
            adapter.run(TEXT)
        thread_id, = adapter.abandoned_session_ids
        graph = adapter._graphs[RetrievalMode.GROUNDED]
        resumed = graph.invoke(Command(resume="y"), _config(thread_id))
        self.assertEqual(resumed["store_status"], "stored")
        self.assertEqual(len(store.saved), 1)
        self.assertTrue(adapter.abandon_session(thread_id))
        self.assert_thread_deleted(saver, thread_id)

    def test_operator_failure_and_keyboard_interrupt_preserve_checkpoint(self) -> None:
        for failure in (OSError("terminal disconnected"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__):
                saver = build_checkpointer()
                operator = _Operator()
                adapter = _adapter(saver=saver, store=_Store(), interaction=operator)
                with patch.object(operator, "collect", side_effect=failure):
                    with self.assertRaises(type(failure)):
                        adapter.run(TEXT)
                thread_id, = adapter.abandoned_session_ids
                self.assertTrue(adapter._graphs[RetrievalMode.GROUNDED].get_state(
                    _config(thread_id)).interrupts)
                adapter.abandon_session(thread_id)
                self.assert_thread_deleted(saver, thread_id)

    def test_failed_deletion_remains_available_for_cleanup_retry(self) -> None:
        saver = build_checkpointer()
        adapter = _adapter(saver=saver)
        with patch.object(saver, "delete_thread", side_effect=RuntimeError("cleanup failed")):
            with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
                adapter.run(TEXT)
            thread_id, = adapter.abandoned_session_ids
            with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
                adapter.abandon_session(thread_id)
            self.assertEqual(adapter.abandoned_session_ids, (thread_id,))
        self.assertTrue(adapter.abandon_session(thread_id))
        self.assert_thread_deleted(saver, thread_id)

    def test_two_simultaneous_sessions_abandon_one_and_resume_the_other(self) -> None:
        waiting, release = Event(), Event()

        class ConcurrentOperator(_Operator):
            def collect(self) -> str:
                if current_thread().name.startswith("pending"):
                    waiting.set()
                    if not release.wait(10):
                        raise TimeoutError("test approval was not released")
                    return "y"
                raise OSError("abandoned terminal")

        saver, store = build_checkpointer(), _Store()
        adapter = _adapter(saver=saver, store=store, interaction=ConcurrentOperator())
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="pending") as pool:
            future = pool.submit(adapter.run, TEXT)
            try:
                self.assertTrue(waiting.wait(10))
                active_id, = saver.storage
                self.assertFalse(adapter.abandon_session(active_id))
                with self.assertRaises(OSError):
                    adapter.run(TEXT)
                abandoned_id, = adapter.abandoned_session_ids
                self.assertNotEqual(active_id, abandoned_id)
                self.assertTrue(adapter.abandon_session(abandoned_id))
                self.assert_thread_deleted(saver, abandoned_id)
                self.assertTrue(adapter._graphs[RetrievalMode.GROUNDED].get_state(
                    _config(active_id)).interrupts)
                self.assertEqual(store.saved, [])
            finally:
                release.set()
            self.assertIsNotNone(future.result(timeout=10).verdict)
        self.assertEqual(len(store.saved), 1)
        self.assert_thread_deleted(saver, active_id)
        self.assertEqual(adapter.abandoned_session_ids, ())


if __name__ == "__main__":
    unittest.main()
