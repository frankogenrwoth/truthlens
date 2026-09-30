"""Questions and answers for human-in-the-loop workflow steps.

Pure domain models for asking a person something mid-run: the question
shapes (`YES_NO`, `CHOICE`, `TEXT`), the parsed answer, and the
deterministic parser that turns whatever the user typed into a typed
value. No framework imports — asking is transport-agnostic, parsing is
pure logic.

`parse_answer` is the single validation point: a raw string is only ever
promoted to a typed value if it is unambiguous for the question's kind,
otherwise it returns a `ParseResult` carrying the error to re-prompt with.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, replace


class QuestionKind(str, enum.Enum):
    """The shapes of question the framework knows how to ask."""

    YES_NO = "yes_no"  # boolean answer, default yes
    CHOICE = "choice"  # one of N numbered options, by index or value
    TEXT = "text"  # free-form string


_TRUE_TOKENS = frozenset({"y", "yes", "true", "1", "on", "ok", "sure"})
_FALSE_TOKENS = frozenset({"n", "no", "false", "0", "off"})


@dataclass(frozen=True)
class QuestionOption:
    """One selectable answer in a `CHOICE` question.

    `value` is the stable machine-readable identity (what lands in the
    parsed answer); `label` is what the user reads.
    """

    value: str
    label: str
    description: str = ""


@dataclass(frozen=True)
class Question:
    """A single question put to the user while the workflow is suspended."""

    id: str
    prompt: str
    kind: QuestionKind
    options: tuple[QuestionOption, ...] = ()
    default: object | None = None
    required: bool = False
    max_attempts: int = 3
    hint: str = ""
    attempt: int = 1
    error: str = ""

    def retry(self, error: str) -> Question:
        """Return the same question carrying `error` for the next attempt.

        The attempt counter advances so an interaction layer can stop
        re-prompting once `max_attempts` is exhausted, and so the user
        sees how many tries are left.
        """
        return replace(self, attempt=self.attempt + 1, error=error)

    @property
    def attempts_left(self) -> int:
        """How many further answers are accepted before giving up."""
        return max(0, self.max_attempts - self.attempt + 1)


@dataclass(frozen=True)
class Answer:
    """A validated answer to a `Question`.

    `auto` marks an answer that was assumed rather than typed — the
    non-interactive path, where nobody was available to be asked and the
    question's default was applied. `attempts` counts how many prompts it
    took (1 when accepted first time).
    """

    question_id: str
    raw: str
    value: object
    attempts: int = 1
    auto: bool = False


@dataclass(frozen=True)
class ParseResult:
    """Outcome of parsing one raw answer. `error` is empty when `ok`."""

    ok: bool
    value: object = None
    error: str = ""

    @classmethod
    def success(cls, value: object) -> ParseResult:
        return cls(ok=True, value=value)

    @classmethod
    def failure(cls, error: str) -> ParseResult:
        return cls(ok=False, error=error)


def parse_answer(question: Question, raw: str) -> ParseResult:
    """Parse `raw` against `question`'s kind, or explain why it cannot be.

    An empty/blank answer resolves to the question's `default` when one is
    set, which is what lets the non-interactive path reuse the same
    question definitions without special-casing them.
    """
    text = (raw or "").strip()

    if not text:
        if question.default is not None:
            return ParseResult.success(question.default)
        if question.kind is QuestionKind.TEXT and not question.required:
            return ParseResult.success("")
        return ParseResult.failure(
            "an answer is required" if question.required else "no answer given"
        )

    if question.kind is QuestionKind.YES_NO:
        return _parse_yes_no(text)
    if question.kind is QuestionKind.CHOICE:
        return _parse_choice(question, text)
    return _parse_text(question, text)


def _parse_yes_no(text: str) -> ParseResult:
    token = text.strip().strip(".!?").lower()
    if token in _TRUE_TOKENS:
        return ParseResult.success(True)
    if token in _FALSE_TOKENS:
        return ParseResult.success(False)
    return ParseResult.failure("please answer yes or no")


def _parse_choice(question: Question, text: str) -> ParseResult:
    options = question.options
    if not options:
        return ParseResult.failure("this question has no options")

    token = text.strip().lstrip("#").strip().lower()
    numeric = token.rstrip(".,)").strip()
    if numeric.isdigit():
        index = int(numeric) - 1
        if 0 <= index < len(options):
            return ParseResult.success(options[index].value)
        return ParseResult.failure(
            f"pick a number between 1 and {len(options)}"
        )

    for option in options:
        if token in {option.value.lower(), option.label.lower()}:
            return ParseResult.success(option.value)
    valid = ", ".join(str(index) for index in range(1, len(options) + 1))
    return ParseResult.failure(f"pick one of: {valid}")


def _parse_text(question: Question, text: str) -> ParseResult:
    value = " ".join(text.split())
    if question.required and not value:
        return ParseResult.failure("an answer is required")
    return ParseResult.success(value)


def approval_question(
    question_id: str,
    *,
    prompt: str,
    detail: str = "",
    default_approved: bool = True,
    max_attempts: int = 3,
) -> Question:
    """Build the standard yes/no permission question for a side effect.

    Shared by every approval gate so the wording, the fail-safe default,
    and the retry budget stay identical across tools.
    """
    return Question(
        id=question_id,
        prompt=prompt,
        kind=QuestionKind.YES_NO,
        default=default_approved,
        max_attempts=max_attempts,
        hint=detail,
    )
