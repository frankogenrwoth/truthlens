"""Unit tests for the store_document approval gate.

`store_document` is the pipeline's one side-effecting tool, so it may only
run after the operator consents. These tests cover `require_approval` and
`build_store_document_node` directly, plus the gate's behaviour end to end
through a compiled pipeline over a checkpointer.
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.adapters.langchain_text_adapter import LangChainTextAdapter
from src.domain.interaction import Answer, Question
from src.domain.models import (
    Claim,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    Verdict,
    VerdictCategory,
    WebSearchResponse,
)
from src.infrastructure.approval import require_approval
from src.infrastructure.checkpointer import build_checkpointer
from src.infrastructure.investigation_store import SqliteInvestigationStore
from src.infrastructure.llm_client import MockLLMClient
from src.infrastructure.pipeline.nodes import build_store_document_node
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway
from src.infrastructure.user_interaction import (
    NO_ANSWER,
    ConsoleUserInteraction,
    NonInteractiveUserInteraction,
)


# --- doubles -------------------------------------------------------------


class _ScriptedInteraction:
    """Replays canned answers and records the questions it was asked."""

    def __init__(self, *answers: object, default: object = True) -> None:
        self._answers = list(answers)
        self._default = default
        self.questions: list[Question] = []

    def ask(self, question: Question) -> Answer:
        self.questions.append(question)
        raw = self._answers.pop(0) if self._answers else ""
        if raw == "":
            return Answer(question.id, "", self._default, auto=True)
        return Answer(question.id, str(raw), question.default)

    def present(self, payload: dict[str, Any]) -> None:
        return None

    def collect(self) -> str:
        return ""


class _ExplodingInteraction:
    """An interaction layer that cannot establish consent."""

    def ask(self, question: Question) -> Answer:
        raise RuntimeError("no transport available")

    def present(self, payload: dict[str, Any]) -> None:
        return None

    def collect(self) -> str:
        return ""


class _ScriptedOperator(ConsoleUserInteraction):
    """A console interaction whose terminal reads are scripted.

    Subclassing keeps the real suspend/resume path: `ask` still calls
    `interrupt()`, so the graph genuinely suspends and the adapter
    genuinely drives `present`/`collect`. Only the I/O boundary is
    replaced, so `input()` is never called.
    """

    def __init__(self, answers: list[str]) -> None:
        super().__init__(interactive=True)
        self._answers = list(answers)
        self.prompts: list[dict[str, Any]] = []

    def present(self, payload: dict[str, Any]) -> None:
        self.prompts.append(payload)

    def collect(self) -> str:
        # Running out of script stands in for losing the operator
        # (EOF), not for pressing Enter — so it must not resolve a default.
        return self._answers.pop(0) if self._answers else NO_ANSWER


class _SilentOperator(NonInteractiveUserInteraction):
    """Unattended run: applies defaults, records if it is ever prompted."""

    def __init__(self) -> None:
        self.prompts: list[dict[str, Any]] = []

    def present(self, payload: dict[str, Any]) -> None:
        self.prompts.append(payload)


class _RecordingStore:
    """In-memory stand-in that records what it was asked to save."""

    def __init__(self, *, fail: bool = False) -> None:
        self.saved: list[Investigation] = []
        self.fail = fail

    def save(self, investigation: Investigation) -> str:
        if self.fail:
            raise RuntimeError("disk full")
        self.saved.append(investigation)
        return investigation.id

    def get(self, record_id: str) -> Investigation | None:
        return next((i for i in self.saved if i.id == record_id), None)

    def list(self, *, limit: int = 50) -> list[Investigation]:
        return self.saved[-limit:]


class _EmptyRetriever:
    def search(self, query: str, top_k: int = 5) -> list[dict]:
        return []


class _EmptySearch:
    def search(self, query: str, **_: object) -> WebSearchResponse:
        return WebSearchResponse(query=query, answer=None, results=[])


# --- fixtures ------------------------------------------------------------


def _investigation(record_id: str = "inv-1") -> Investigation:
    now = datetime(2026, 9, 30, tzinfo=timezone.utc)
    return Investigation(
        id=record_id,
        claim=Claim(text="Kampala is the capital of Uganda"),
        status=InvestigationStatus.COMPLETED,
        steps_taken=6,
        created_at=now,
        completed_at=now,
        mode=RetrievalMode.GROUNDED,
        verdict=Verdict(category=VerdictCategory.SUPPORTED, explanation="Agreed."),
    )


def _state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "claim": "Kampala is the capital of Uganda",
        "mode": RetrievalMode.GROUNDED,
        "investigation": _investigation(),
        "steps": 5,
        "trace": [],
    }
    state.update(overrides)
    return state


def _adapter(interaction: Any, store: SqliteInvestigationStore) -> LangChainTextAdapter:
    return LangChainTextAdapter(
        llm=MockLLMClient(model="mock"),
        prompts=PromptLoader(),
        tools=ToolGateway(search=_EmptySearch(), corpus=_EmptyRetriever()),
        interaction=interaction,
        store=store,
        approval_enabled=True,
        checkpointer=build_checkpointer(),
    )


# --- tests ---------------------------------------------------------------


class RequireApprovalTest(unittest.TestCase):
    def test_asks_a_yes_no_permission_question_naming_the_tool(self) -> None:
        interaction = _ScriptedInteraction(default=True)
        result = require_approval(
            interaction,
            tool="store_document",
            prompt="Save this investigation?",
            detail='record "Kampala"',
        )

        self.assertTrue(result.approved)
        question = interaction.questions[0]
        self.assertEqual(question.id, "approve_store_document")
        self.assertEqual(question.kind.value, "yes_no")
        self.assertIs(question.default, True)
        self.assertIn("Kampala", question.hint)

    def test_refusal_is_reported_as_not_approved(self) -> None:
        interaction = _ScriptedInteraction(default=False)
        result = require_approval(
            interaction, tool="store_document", prompt="Save this investigation?"
        )
        self.assertFalse(result.approved)
        self.assertEqual(result.question_id, "approve_store_document")

    def test_a_default_of_false_makes_non_answers_refuse(self) -> None:
        interaction = _ScriptedInteraction(default=False)
        result = require_approval(
            interaction,
            tool="store_document",
            prompt="Save this investigation?",
            default_approved=False,
        )
        self.assertFalse(result.approved)

    def test_failure_to_ask_refuses_rather_than_writing(self) -> None:
        result = require_approval(
            _ExplodingInteraction(), tool="store_document", prompt="Save?"
        )
        self.assertFalse(result.approved)


class StoreDocumentNodeTest(unittest.TestCase):
    def test_approved_write_stores_and_reports_the_record_id(self) -> None:
        store = _RecordingStore()
        node = build_store_document_node(_ScriptedInteraction(), store)

        out = node(_state())

        self.assertEqual(out["store_status"], "stored")
        self.assertEqual(out["store_record_id"], "inv-1")
        self.assertEqual(len(store.saved), 1)
        # A delta, not a running total — see the reducers note in nodes.py.
        self.assertEqual(out["steps"], 1)
        self.assertEqual(out["trace"][-1]["node"], "save_verdict")

    def test_declined_write_skips_the_store_without_failing(self) -> None:
        store = _RecordingStore()
        node = build_store_document_node(_ScriptedInteraction(default=False), store)

        out = node(_state())

        self.assertEqual(out["store_status"], "declined")
        self.assertIsNone(out["store_record_id"])
        self.assertEqual(store.saved, [])

    def test_auto_approval_is_flagged_on_the_result(self) -> None:
        store = _RecordingStore()
        node = build_store_document_node(NonInteractiveUserInteraction(), store)

        out = node(_state())

        self.assertEqual(out["store_status"], "stored")
        self.assertTrue(out["store_auto_approved"])
        self.assertIs(store.saved[0].memory_reuse_allowed, False)

    def test_approval_disabled_never_asks(self) -> None:
        interaction = _ScriptedInteraction(default=False)
        store = _RecordingStore()
        node = build_store_document_node(interaction, store, approval_enabled=False)

        out = node(_state())

        self.assertEqual(out["store_status"], "stored")
        self.assertEqual(interaction.questions, [])  # gate bypassed entirely
        self.assertEqual(len(store.saved), 1)
        self.assertIs(store.saved[0].memory_reuse_allowed, False)

    def test_storage_approval_paths_persist_cases_without_reuse_consent(self) -> None:
        for approval_enabled in (True, False):
            with self.subTest(approval_enabled=approval_enabled):
                with tempfile.TemporaryDirectory() as tmp:
                    with SqliteInvestigationStore(Path(tmp) / "consent.db") as store:
                        node = build_store_document_node(
                            NonInteractiveUserInteraction(), store,
                            approval_enabled=approval_enabled,
                        )
                        out = node(_state())
                        self.assertEqual(out["store_status"], "stored")
                        self.assertTrue(out["store_auto_approved"])
                        self.assertIs(store.get("inv-1").memory_reuse_allowed, False)

    def test_storage_failure_is_recorded_not_raised(self) -> None:
        store = _RecordingStore(fail=True)
        node = build_store_document_node(NonInteractiveUserInteraction(), store)

        out = node(_state())

        self.assertEqual(out["store_status"], "failed")
        self.assertIsNone(out["store_record_id"])

    def test_missing_investigation_is_skipped(self) -> None:
        store = _RecordingStore()
        node = build_store_document_node(NonInteractiveUserInteraction(), store)

        out = node({**_state(), "investigation": None})

        self.assertEqual(out["store_status"], "skipped")
        self.assertEqual(store.saved, [])

    def test_writes_through_to_a_real_sqlite_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "approvals.db"
            with SqliteInvestigationStore(db_path) as store:
                node = build_store_document_node(
                    NonInteractiveUserInteraction(), store
                )
                out = node(_state())
            self.assertEqual(out["store_status"], "stored")

            with SqliteInvestigationStore(db_path) as store:
                loaded = store.get(out["store_record_id"])
                self.assertIsNotNone(loaded)
                assert loaded is not None
                self.assertEqual(loaded.claim.text, "Kampala is the capital of Uganda")
                assert loaded.verdict is not None
                self.assertIs(loaded.verdict.category, VerdictCategory.SUPPORTED)


class PipelineApprovalGateTest(unittest.TestCase):
    """The gate in its real position: a compiled pipeline over a checkpointer."""

    def test_interactive_run_asks_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteInvestigationStore(Path(tmp) / "pipeline.db")
            store.open()
            operator = _ScriptedOperator(["n"])
            adapter = _adapter(operator, store)

            investigation = adapter.run("Kampala is the capital")

            self.assertEqual(len(operator.prompts), 1)
            self.assertIn(
                "save the finished investigation", operator.prompts[0]["prompt"]
            )
            self.assertEqual(store.count(), 0)  # refused

            # The verdict survives a declined save.
            self.assertIsNotNone(investigation.verdict)
            self.assertEqual(investigation.status, InvestigationStatus.COMPLETED)
            store.close()

    def test_interactive_run_saves_when_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteInvestigationStore(Path(tmp) / "pipeline.db")
            store.open()
            operator = _ScriptedOperator(["y"])
            adapter = _adapter(operator, store)

            investigation = adapter.run("Kampala is the capital")

            self.assertEqual(len(operator.prompts), 1)
            self.assertEqual(store.count(), 1)
            self.assertIsNotNone(store.get(investigation.id))
            self.assertIs(store.get(investigation.id).memory_reuse_allowed, False)
            store.close()

    def test_interactive_run_reprompts_an_unparseable_answer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteInvestigationStore(Path(tmp) / "pipeline.db")
            store.open()
            operator = _ScriptedOperator(["maybe", "y"])
            adapter = _adapter(operator, store)

            adapter.run("Kampala is the capital")

            self.assertEqual(len(operator.prompts), 2)
            self.assertEqual(operator.prompts[0]["attempt"], 1)
            self.assertEqual(operator.prompts[1]["attempt"], 2)
            self.assertIn("yes or no", operator.prompts[1]["error"])
            self.assertEqual(store.count(), 1)  # approved on the retry
            store.close()

    def test_non_interactive_run_saves_without_asking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteInvestigationStore(Path(tmp) / "pipeline.db")
            store.open()
            operator = _SilentOperator()
            adapter = _adapter(operator, store)

            investigation = adapter.run("Kampala is the capital")

            self.assertEqual(operator.prompts, [])  # never suspended
            self.assertEqual(store.count(), 1)  # assumed approved
            self.assertIsNotNone(store.get(investigation.id))
            self.assertIs(store.get(investigation.id).memory_reuse_allowed, False)
            store.close()

    def test_operator_who_never_answers_cannot_get_a_write_through(self) -> None:
        """The gate is fail-open for unattended runs, not for absent answers.

        With no operator ever typing, an interactive session must decline:
        resolving the fail-open default here would let a dead terminal
        approve a database write.
        """
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteInvestigationStore(Path(tmp) / "tl.db")
            operator = _ScriptedOperator([])  # nobody home from the start
            adapter = LangChainTextAdapter(
                llm=MockLLMClient(model="mock"),
                prompts=PromptLoader(),
                tools=ToolGateway(
                    search=_EmptySearch(), corpus=_EmptyRetriever()
                ),
                interaction=operator,
                store=store,
                approval_enabled=True,
            )

            investigation = adapter.run("Kampala is the capital")

            self.assertEqual(investigation.status, InvestigationStatus.COMPLETED)
            self.assertEqual(len(operator.prompts), 1)  # it did ask
            self.assertEqual(store.count(), 0)  # ...and was not granted
            store.close()

    def test_no_store_configured_skips_the_node_entirely(self) -> None:
        """A run with no persistence wired never asks about a write."""
        adapter = LangChainTextAdapter(
            llm=MockLLMClient(model="mock"),
            prompts=PromptLoader(),
            tools=ToolGateway(search=_EmptySearch(), corpus=_EmptyRetriever()),
            interaction=_ScriptedOperator([]),
            approval_enabled=True,
        )
        operator = adapter._interaction  # noqa: SLF001 — assert no prompt

        investigation = adapter.run("Kampala is the capital")

        self.assertEqual(getattr(operator, "prompts", []), [])
        self.assertEqual(investigation.status, InvestigationStatus.COMPLETED)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
