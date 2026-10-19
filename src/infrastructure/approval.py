"""Approval gates for side-effecting tools.

A side-effecting tool changes state outside the process (a database
write, a sent message, a created file). Those calls are gated on human
permission: the gate asks the operator through `UserInteractionPort` and
reports back whether the action may proceed.

Approval is deliberately kept separate from `ToolPermissions`
(`src/domain/permissions.py`), which answers "is this tool permitted in
this mode" at wiring time. Approval answers "does this person consent to
this specific write" at run time. A tool can be permitted by mode and
still require consent, and vice versa.

Unattended runs can finish without writing: automatic answers are recorded
but cannot establish human consent. A protected action requires an explicit
positive answer to its own question.
"""

from __future__ import annotations

from dataclasses import dataclass

from langgraph.errors import GraphBubbleUp

from src.application.interfaces import UserInteractionPort
from src.domain.interaction import Answer, approval_question


@dataclass(frozen=True)
class ApprovalResult:
    """Outcome of an approval gate."""

    approved: bool
    question_id: str
    attempts: int = 1
    auto: bool = False
    raw: str = ""

    @classmethod
    def granted(
        cls, question_id: str, *, attempts: int = 1, auto: bool = False, raw: str = ""
    ) -> ApprovalResult:
        return cls(
            approved=True,
            question_id=question_id,
            attempts=attempts,
            auto=auto,
            raw=raw,
        )

    @classmethod
    def denied(
        cls, question_id: str, *, attempts: int = 1, auto: bool = False, raw: str = ""
    ) -> ApprovalResult:
        return cls(
            approved=False,
            question_id=question_id,
            attempts=attempts,
            auto=auto,
            raw=raw,
        )


def require_approval(
    interaction: UserInteractionPort,
    *,
    tool: str,
    prompt: str,
    detail: str = "",
    default_approved: bool = False,
    max_attempts: int = 3,
) -> ApprovalResult:
    """Ask permission to run the side-effecting `tool`.

    `prompt` states the consequence in the user's terms; `detail` names the
    concrete target (which record, which path) so consent is informed.

    Never raises. Consent that cannot be established is refused rather than
    assumed: a prompt whose retries run out, one the operator abandons
    (stdin EOF), and one that fails outright all resolve to "not approved",
    so a crash or a typo cannot approve a write. Automatic answers and
    answers belonging to a different question are refused. The default is
    false so a blank console response also refuses the action.
    """
    question = approval_question(
        f"approve_{tool}",
        prompt=prompt,
        detail=detail,
        default_approved=default_approved,
        max_attempts=max_attempts,
    )
    try:
        answer: Answer = interaction.ask(question)
    except GraphBubbleUp:
        # The interaction layer suspended the run to reach a human. This is
        # how the gate works, not a failure — and `GraphInterrupt` is an
        # `Exception` subclass, so it must be re-raised explicitly or it
        # would be caught below and read as a refusal.
        raise
    except Exception:  # noqa: BLE001 — consent cannot be established, so refuse
        return ApprovalResult.denied(question.id)

    if not isinstance(answer, Answer):
        return ApprovalResult.denied(question.id)
    approved = answer.question_id == question.id and answer.value is True and not answer.auto
    if approved:
        return ApprovalResult.granted(
            question.id,
            attempts=answer.attempts,
            auto=answer.auto,
            raw=answer.raw,
        )
    return ApprovalResult.denied(
        question.id,
        attempts=answer.attempts,
        auto=answer.auto,
        raw=answer.raw,
    )
