"""Unit tests for the human-in-the-loop interaction framework.

Covers the deterministic parser for all three question kinds, the
re-prompt loop over a real compiled LangGraph (suspend -> bad answer ->
re-suspend -> good answer), and the non-interactive degradation used by
unattended runs.
"""

from __future__ import annotations

import unittest
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from src.domain.interaction import (
    Answer,
    Question,
    QuestionKind,
    QuestionOption,
    approval_question,
    parse_answer,
)
from src.infrastructure.checkpointer import build_checkpointer
from src.infrastructure.user_interaction import (
    NO_ANSWER,
    ConsoleUserInteraction,
    NonInteractiveUserInteraction,
)


def _yes_no(default: bool = True) -> Question:
    return Question(id="q", prompt="Proceed?", kind=QuestionKind.YES_NO, default=default)


def _choice() -> Question:
    return Question(
        id="c",
        prompt="Pick one",
        kind=QuestionKind.CHOICE,
        options=(
            QuestionOption(value="store", label="Save it"),
            QuestionOption(value="draft", label="Save as draft"),
            QuestionOption(value="discard", label="Discard it"),
        ),
    )


def _text() -> Question:
    return Question(id="t", prompt="Add context", kind=QuestionKind.TEXT)


class YesNoParsingTest(unittest.TestCase):
    def test_accepts_positive_spellings(self) -> None:
        for raw in ("y", "Yes", " YES ", "true", "1", "on", "ok", "sure", "y."):
            with self.subTest(raw=raw):
                result = parse_answer(_yes_no(), raw)
                self.assertTrue(result.ok)
                self.assertIs(result.value, True)

    def test_accepts_negative_spellings(self) -> None:
        for raw in ("n", "No", "NO", "false", "0", "off"):
            with self.subTest(raw=raw):
                result = parse_answer(_yes_no(), raw)
                self.assertTrue(result.ok)
                self.assertIs(result.value, False)

    def test_rejects_anything_else(self) -> None:
        result = parse_answer(_yes_no(), "maybe")
        self.assertFalse(result.ok)
        self.assertIn("yes or no", result.error)

    def test_blank_falls_back_to_default(self) -> None:
        self.assertIs(parse_answer(_yes_no(True), "").value, True)
        self.assertIs(parse_answer(_yes_no(False), "  ").value, False)

    def test_blank_without_default_is_an_error(self) -> None:
        question = Question(id="q", prompt="Proceed?", kind=QuestionKind.YES_NO)
        result = parse_answer(question, "")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "no answer given")


class ChoiceParsingTest(unittest.TestCase):
    def test_accepts_one_based_index(self) -> None:
        self.assertEqual(parse_answer(_choice(), "1").value, "store")
        self.assertEqual(parse_answer(_choice(), "2").value, "draft")
        self.assertEqual(parse_answer(_choice(), "3").value, "discard")

    def test_accepts_index_punctuation_and_hash(self) -> None:
        for raw in ("2.", "2)", "#2"):
            with self.subTest(raw=raw):
                self.assertEqual(parse_answer(_choice(), raw).value, "draft")

    def test_accepts_option_value_or_label(self) -> None:
        self.assertEqual(parse_answer(_choice(), "DISCARD").value, "discard")
        self.assertEqual(parse_answer(_choice(), "Save as draft").value, "draft")

    def test_rejects_out_of_range_index(self) -> None:
        result = parse_answer(_choice(), "9")
        self.assertFalse(result.ok)
        self.assertIn("between 1 and 3", result.error)

    def test_rejects_zero_and_unknown_words(self) -> None:
        self.assertFalse(parse_answer(_choice(), "0").ok)
        result = parse_answer(_choice(), "banana")
        self.assertFalse(result.ok)
        self.assertIn("1, 2, 3", result.error)

    def test_choice_without_options_is_an_error(self) -> None:
        question = Question(id="c", prompt="Pick", kind=QuestionKind.CHOICE)
        self.assertFalse(parse_answer(question, "1").ok)


class TextParsingTest(unittest.TestCase):
    def test_returns_trimmed_text(self) -> None:
        self.assertEqual(parse_answer(_text(), "  Kampala  ").value, "Kampala")

    def test_collapses_internal_whitespace(self) -> None:
        self.assertEqual(parse_answer(_text(), "a   b\tc").value, "a b c")

    def test_blank_allowed_when_not_required(self) -> None:
        self.assertTrue(parse_answer(_text(), "").ok)

    def test_blank_rejected_when_required(self) -> None:
        question = Question(
            id="t", prompt="Add context", kind=QuestionKind.TEXT, required=True
        )
        result = parse_answer(question, "   ")
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "an answer is required")


class QuestionRetryTest(unittest.TestCase):
    def test_retry_carries_error_and_advances_attempt(self) -> None:
        question = _yes_no().retry("please answer yes or no")
        self.assertEqual(question.attempt, 2)
        self.assertEqual(question.error, "please answer yes or no")
        self.assertEqual(question.attempts_left, 2)

    def test_attempts_left_counts_down_to_zero(self) -> None:
        question = Question(
            id="q", prompt="?", kind=QuestionKind.YES_NO, default=True, max_attempts=1
        )
        self.assertEqual(question.attempts_left, 1)
        self.assertEqual(question.retry("bad").attempts_left, 0)


class ApprovalQuestionTest(unittest.TestCase):
    def test_is_yes_no_defaulting_to_approved(self) -> None:
        question = approval_question("approve_x", prompt="Save?", detail="record 1")
        self.assertEqual(question.id, "approve_x")
        self.assertIs(question.kind, QuestionKind.YES_NO)
        self.assertIs(question.default, True)
        self.assertEqual(question.hint, "record 1")


class NonInteractiveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.interaction = NonInteractiveUserInteraction()

    def test_applies_default_and_marks_auto(self) -> None:
        answer = self.interaction.ask(_yes_no(True))
        self.assertIs(answer.value, True)
        self.assertTrue(answer.auto)
        self.assertEqual(answer.raw, "")

    def test_honours_a_negative_default(self) -> None:
        self.assertIs(self.interaction.ask(_yes_no(False)).value, False)

    def test_blank_free_text_is_answered_empty(self) -> None:
        answer = self.interaction.ask(_text())
        self.assertEqual(answer.value, "")
        self.assertTrue(answer.auto)

    def test_present_and_collect_are_inert(self) -> None:
        self.assertIsNone(self.interaction.present({"prompt": "Save?"}))
        # Never pretends the operator typed something.
        self.assertEqual(self.interaction.collect(), NO_ANSWER)


class ConsoleRenderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.interaction = ConsoleUserInteraction(interactive=True)

    def test_renders_yes_no_with_prompt_and_hint(self) -> None:
        text = self.interaction.render(
            {
                "kind": "yes_no",
                "prompt": "Save this investigation?",
                "hint": 'record "Kampala"',
            }
        )
        self.assertIn("Save this investigation?", text)
        self.assertIn("[y/n]", text)
        self.assertIn('record "Kampala"', text)

    def test_renders_numbered_options(self) -> None:
        text = self.interaction.render(
            {
                "kind": "choice",
                "prompt": "Pick one",
                "options": [
                    {"value": "store", "label": "Save it"},
                    {"value": "draft", "label": "Save as draft"},
                ],
            }
        )
        self.assertIn("1) Save it", text)
        self.assertIn("2) Save as draft", text)
        self.assertNotIn("[y/n]", text)

    def test_renders_error_and_attempt_counter_on_retry(self) -> None:
        text = self.interaction.render(
            {
                "kind": "yes_no",
                "prompt": "Save this investigation?",
                "error": "please answer yes or no",
                "attempt": 2,
                "max_attempts": 3,
            }
        )
        self.assertIn("! please answer yes or no", text)
        self.assertIn("attempt 2 of 3", text)


class _AskState(TypedDict, total=False):
    answer: Answer


def _build_ask_graph(interaction: ConsoleUserInteraction) -> Any:
    """Graph whose single node asks `interaction` a yes/no question."""

    def ask(state: _AskState) -> _AskState:
        return {"answer": interaction.ask(_yes_no(True))}

    builder = StateGraph(_AskState)
    builder.add_node("ask", ask)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", END)
    return builder.compile(checkpointer=build_checkpointer())


class ConsoleSuspendResumeTest(unittest.TestCase):
    """The suspend -> prompt -> resume loop, over a real compiled graph."""

    def setUp(self) -> None:
        self.graph = _build_ask_graph(ConsoleUserInteraction(interactive=True))
        self.config = {"configurable": {"thread_id": "test-thread"}}

    def _pending(self, result: dict[str, Any]) -> dict[str, Any]:
        interrupts = result.get("__interrupt__") or []
        self.assertTrue(interrupts, "expected the graph to suspend")
        return interrupts[0].value

    def test_first_invoke_suspends_with_the_question(self) -> None:
        pending = self._pending(self.graph.invoke({"answer": None}, self.config))
        self.assertEqual(pending["prompt"], "Proceed?")
        self.assertEqual(pending["kind"], "yes_no")
        self.assertEqual(pending["attempt"], 1)

    def test_invalid_answer_reprompts_with_the_error(self) -> None:
        self.graph.invoke({"answer": None}, self.config)
        pending = self._pending(
            self.graph.invoke(Command(resume="maybe"), self.config)
        )
        self.assertEqual(pending["attempt"], 2)
        self.assertIn("yes or no", pending["error"])

    def test_valid_answer_resumes_and_completes(self) -> None:
        self.graph.invoke({"answer": None}, self.config)
        self.graph.invoke(Command(resume="maybe"), self.config)
        result = self.graph.invoke(Command(resume="y"), self.config)

        self.assertNotIn("__interrupt__", result)
        self.assertIs(result["answer"].value, True)
        self.assertEqual(result["answer"].raw, "y")
        self.assertEqual(result["answer"].attempts, 2)
        self.assertFalse(result["answer"].auto)

    def test_exhausted_retries_refuse_rather_than_take_the_default(self) -> None:
        # attempt 1, then two rejected answers pushing it to the max.
        pending = self._pending(self.graph.invoke({"answer": None}, self.config))
        self.assertEqual(pending["attempt"], 1)
        for expected in (2, 3):
            pending = self._pending(
                self.graph.invoke(Command(resume="maybe"), self.config)
            )
            self.assertEqual(pending["attempt"], expected)

        result = self.graph.invoke(Command(resume="maybe"), self.config)
        self.assertNotIn("__interrupt__", result)
        # Defaults are fail-open for unattended runs; a human who never gave
        # a valid answer must not have one applied on their behalf.
        self.assertIsNone(result["answer"].value)
        self.assertEqual(result["answer"].attempts, 3)
        self.assertFalse(result["answer"].auto)

    def test_lost_operator_refuses_instead_of_taking_the_default(self) -> None:
        # stdin hits EOF (Ctrl-D) before the operator answers anything.
        pending = self._pending(self.graph.invoke({"answer": None}, self.config))
        self.assertEqual(pending["attempt"], 1)

        result = self.graph.invoke(Command(resume=NO_ANSWER), self.config)
        self.assertNotIn("__interrupt__", result)
        self.assertIsNone(result["answer"].value)
        self.assertFalse(result["answer"].auto)

    def test_blank_line_is_a_deliberate_answer_and_takes_the_default(self) -> None:
        # "" is Enter pressed on purpose, which is not the same as EOF.
        self.graph.invoke({"answer": None}, self.config)
        result = self.graph.invoke(Command(resume=""), self.config)
        self.assertNotIn("__interrupt__", result)
        self.assertIs(result["answer"].value, True)
        self.assertFalse(result["answer"].auto)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
