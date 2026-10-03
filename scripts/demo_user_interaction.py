"""Interactive demo of the human-in-the-loop question framework.

Runs the real ask machinery — the same `ConsoleUserInteraction` the
pipeline's approval gate uses — inside a compiled LangGraph, so each
question genuinely suspends the graph and resumes from a checkpoint.

Covers all three question kinds:

    1. YES_NO   typed as y/n, with re-prompting on garbage input
    2. CHOICE   answered by option number
    3. TEXT     free-form, with a required-field check

Then it shows the non-interactive path: the same questions answered with
their defaults and no prompting at all.

Usage:

    python scripts/demo_user_interaction.py
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from src.adapters.langchain_text_adapter import run_with_interactions
from src.domain.interaction import (
    Answer,
    Question,
    QuestionKind,
    QuestionOption,
)
from src.infrastructure.checkpointer import build_checkpointer
from src.infrastructure.user_interaction import (
    ConsoleUserInteraction,
    NonInteractiveUserInteraction,
)


class DemoState(TypedDict, total=False):
    answers: list[Answer]


YES_NO = Question(
    id="confirm_run",
    prompt="Run the verification now?",
    kind=QuestionKind.YES_NO,
    default=True,
    hint="answer y or n — anything else will be rejected and re-asked",
)

CHOICE = Question(
    id="pick_mode",
    prompt="Which evidence mode should be used?",
    kind=QuestionKind.CHOICE,
    options=(
        QuestionOption(value="grounded", label="Grounded", description="corpus + web"),
        QuestionOption(value="ungrounded", label="Ungrounded", description="web only"),
        QuestionOption(value="corpus-only", label="Corpus only", description="no web"),
    ),
    default="grounded",
)

TEXT = Question(
    id="extra_context",
    prompt="Any extra context to include in the report?",
    kind=QuestionKind.TEXT,
    hint="optional — press enter to skip",
)


def _build_graph(interaction: Any) -> Any:
    """A graph whose single node asks all three questions in order."""

    def interview(state: DemoState) -> DemoState:
        answers = list(state.get("answers", []))
        for question in (YES_NO, CHOICE, TEXT):
            answers.append(interaction.ask(question))
        return {"answers": answers}

    builder = StateGraph(DemoState)
    builder.add_node("interview", interview)
    builder.add_edge(START, "interview")
    builder.add_edge("interview", END)
    return builder.compile(checkpointer=build_checkpointer())


def run_interactive() -> None:
    """Drive the graph through the same loop the pipeline adapter uses."""
    interaction = ConsoleUserInteraction(interactive=True)

    print("\n=== Interactive run (the graph suspends on each question) ===\n")
    result = run_with_interactions(
        _build_graph(interaction),
        interaction,
        {"answers": []},
        {"configurable": {"thread_id": "demo-interactive"}},
    )

    for answer in result["answers"]:
        print(
            f"  {answer.question_id}: {answer.value!r} "
            f"(typed {answer.raw!r}, attempts {answer.attempts})"
        )


def run_non_interactive() -> None:
    """Same questions, unattended: defaults applied, nothing prompted."""
    interaction = NonInteractiveUserInteraction()
    print("\n=== Non-interactive run (no prompts, defaults applied) ===\n")

    result = run_with_interactions(
        _build_graph(interaction),
        interaction,
        {"answers": []},
        {"configurable": {"thread_id": "demo-auto"}},
    )

    for answer in result["answers"]:
        print(f"  {answer.question_id}: {answer.value!r} (auto={answer.auto})")


def main() -> None:
    if not sys.stdin.isatty():
        print(
            "This demo needs an interactive terminal — it reads answers with "
            "input().\nRun it directly rather than piping input.",
            file=sys.stderr,
        )
        sys.exit(1)

    run_interactive()
    run_non_interactive()
    print()


if __name__ == "__main__":
    main()
