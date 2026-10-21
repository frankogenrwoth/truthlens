"""Human-in-the-loop interaction implementations for the `UserInteractionPort`.

Two implementations, one contract:

- `ConsoleUserInteraction` suspends the running workflow, prints the
  question on the terminal, and waits for an answer. Used by the CLI.
- `NonInteractiveUserInteraction` never suspends: it applies the
  question's default and marks the answer `auto=True`. Used when nobody
  is there to answer (API requests, CI, piped stdin).

Suspending is done with LangGraph's `interrupt()`, so the graph run
returns control to the caller and resumes from a checkpoint once an
answer arrives. The suspend/resume *loop* lives in the adapter that owns
the compiled graph (see `src/adapters/langchain_text_adapter.py`); this
module only knows how to ask, re-prompt, and render.

The re-prompt policy is here rather than at each call site: an answer that
does not parse against the question's kind is never surfaced to the
workflow. It is fed back to the user with the parser's own error message
until `Question.max_attempts` is exhausted.

Asking the console is not the same as consenting. General questions may
carry defaults; protected-action gates use a refusal default and reject
automatic answers. Applying a default after a failed answer must never
let a typo approve a write.
So a prompt the operator never actually answered — retries exhausted, or
stdin at EOF — resolves to a refusal, never to the default. Only
`NonInteractiveUserInteraction`, which cannot prompt at all, applies a
default (with `auto=True`, recording that nobody was asked).
"""

from __future__ import annotations

import sys

from langgraph.types import interrupt

from src.domain.interaction import (
    Answer,
    Question,
    QuestionKind,
    parse_answer,
)

#: Resume value meaning "the operator never answered".
#:
#: `interrupt()` cannot be resumed with `None`: LangGraph's resume plumbing
#: requires a real value and raises `UnboundLocalError` on `None`. This
#: sentinel rides through the checkpoint instead, and keeps "no answer"
#: distinguishable from `""` — a deliberate Enter, which still resolves the
#: question's default. NUL bytes cannot be typed at a terminal prompt.
NO_ANSWER = "\x00no-answer\x00"


class NonInteractiveUserInteraction:
    """Answers every question with its default and never suspends the graph.

    This is the safe default for unattended runs: no prompt is emitted and
    no checkpoint round-trip happens, so the pipeline executes straight
    through. Protected-action gates reject these automatic answers, so an
    unattended investigation can complete without silently approving a write.
    """

    def ask(self, question: Question) -> Answer:
        parsed = parse_answer(question, "")
        if not parsed.ok:  # pragma: no cover - questions carry a default
            return Answer(
                question_id=question.id,
                raw="",
                value=question.default,
                auto=True,
            )
        return Answer(question_id=question.id, raw="", value=parsed.value, auto=True)

    def present(self, payload: dict[str, object]) -> None:
        """No console to present to — the workflow never suspends."""
        return None

    def collect(self) -> str:
        """No operator to collect from."""
        return NO_ANSWER


class ConsoleUserInteraction:
    """Asks questions on the terminal, suspending the workflow while it waits.

    Suspending requires the graph to be compiled with a checkpointer; the
    adapter owns that and drives the resume loop. When stdin is not an
    interactive terminal there is nobody to ask, so the question's default
    is applied without suspending — the same degradation the console
    metadata prompter uses (`src/infrastructure/prompter.py`).

    Pass `interactive` to override that detection: a caller that already
    knows whether a human is present (the CLI, tests) can state it
    explicitly instead of relying on the process's stdin.
    """

    def __init__(self, *, interactive: bool | None = None) -> None:
        self._interactive = interactive

    def ask(self, question: Question) -> Answer:
        if not self.is_interactive:
            return NonInteractiveUserInteraction().ask(question)

        current = question
        while True:
            raw = interrupt(
                {
                    "id": current.id,
                    "kind": current.kind.value,
                    "prompt": current.prompt,
                    "hint": current.hint,
                    "attempt": current.attempt,
                    "max_attempts": current.max_attempts,
                    "error": current.error,
                    "options": [
                        {"value": option.value, "label": option.label}
                        for option in current.options
                    ],
                }
            )
            # `NO_ANSWER` means nobody answered (EOF). A blank string is a
            # deliberate Enter and still resolves the question's default.
            if raw == NO_ANSWER:
                return _unanswered(current)
            parsed = parse_answer(current, raw)
            if parsed.ok:
                return Answer(
                    question_id=current.id,
                    raw=raw.strip(),
                    value=parsed.value,
                    attempts=current.attempt,
                )
            if current.attempts_left <= 1:
                return _unanswered(current)
            current = current.retry(parsed.error)

    @property
    def is_interactive(self) -> bool:
        """Whether a person is available to answer on this terminal."""
        if self._interactive is not None:
            return self._interactive
        return sys.stdin.isatty()

    # --- rendering / collection (called by the resume loop) ---------------

    def present(self, payload: dict[str, object]) -> str:
        """Render a pending question as terminal text and write it to stdout."""
        text = self.render(payload)
        print(text)
        return text

    def render(self, payload: dict[str, object]) -> str:
        """Format a pending-question payload for display."""
        lines: list[str] = []
        error = str(payload.get("error") or "")
        if error:
            lines.append(f"  ! {error}")
        lines.append(str(payload.get("prompt") or ""))

        options = list(payload.get("options") or [])
        if options:
            for index, option in enumerate(options, start=1):
                label = str(option.get("label", ""))
                value = str(option.get("value", ""))
                suffix = f" -> {value}" if value and value != label else ""
                lines.append(f"  {index}) {label}{suffix}")
        elif payload.get("kind") == QuestionKind.YES_NO.value:
            lines.append("  [y/n]")

        hint = str(payload.get("hint") or "")
        if hint:
            lines.append(f"  ({hint})")

        attempt = int(payload.get("attempt") or 1)
        if attempt > 1:
            lines.append(f"  attempt {attempt} of {payload.get('max_attempts', 1)}")
        return "\n".join(lines)

    def collect(self) -> str:
        """Read one raw answer line from the terminal.

        Returns `NO_ANSWER` on EOF (Ctrl-D, a closed or spent piped stdin) so
        the caller can tell "the operator pressed Enter" apart from "there is
        no operator left to answer". The distinction is load-bearing for
        consent: an unanswered prompt must not be resolved from the
        question's fail-open default just because input ran out.
        """
        try:
            return input("  > ")
        except EOFError:
            return NO_ANSWER


def _unanswered(question: Question) -> Answer:
    """The answer for a prompt the operator never actually gave.

    `value` stays `None`, which every gate reads as a refusal, and `auto`
    stays false so it is distinguishable from the non-interactive path that
    legitimately applies a default. Retrying into a fail-open default would
    let a typo silently approve a database write.
    """
    return Answer(
        question_id=question.id,
        raw="",
        value=None,
        attempts=question.attempt,
    )

