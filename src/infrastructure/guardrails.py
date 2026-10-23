"""Evidence guardrail — reject inappropriate content before verification.

This module provides a content classification layer that runs before claim
extraction. It uses an LLM to detect and reject:

1. Known meme patterns or joke submissions
2. Prompt injection attempts
3. Personal/relationship advice requests
4. Sexual or otherwise inappropriate content

The guardrail is designed to protect the system from abuse and ensure the
tool remains focused on its intended purpose: verifying factual claims
against legal and authoritative sources for lawyers and researchers.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel, Field

from src.application.interfaces import LLMPort

if TYPE_CHECKING:
    from src.application.interfaces import PromptStore


class RejectionCategory(str, Enum):
    """Categories of content that trigger rejection."""

    MEME_OR_JOKE = "meme_or_joke"
    PROMPT_INJECTION = "prompt_injection"
    PERSONAL_ADVICE = "personal_advice"
    SEXUAL_CONTENT = "sexual_content"
    HARMFUL_CONTENT = "harmful_content"
    OFF_TOPIC = "off_topic"


@dataclass(frozen=True)
class GuardrailResult:
    """Result of guardrail classification.

    Attributes:
        allowed: True if the content passes the guardrail, False if rejected
        category: The rejection category if rejected, None if allowed
        reason: Human-readable explanation of why content was rejected
    """

    allowed: bool
    category: RejectionCategory | None = None
    reason: str | None = None

    @classmethod
    def pass_(cls) -> GuardrailResult:
        """Create a passing result."""
        return cls(allowed=True)

    @classmethod
    def reject(cls, category: RejectionCategory, reason: str) -> GuardrailResult:
        """Create a rejection result."""
        return cls(allowed=False, category=category, reason=reason)


class GuardrailClassification(BaseModel):
    """Structured response from the guardrail LLM call."""

    is_appropriate: bool = True
    rejection_category: str | None = None
    reason: str | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)


class GuardrailService:
    """LLM-backed content guardrail for evidence verification.

    This service classifies submitted text to determine if it's appropriate
    for the TruthLens verification pipeline. It's designed to be called
    early in the pipeline (before claim extraction) to reject inappropriate
    content quickly and provide clear feedback to the user.
    """

    def __init__(
        self,
        llm: LLMPort,
        prompt: str | PromptStore,
        *,
        enabled: bool = True,
    ) -> None:
        self.llm = llm
        self._prompt = prompt
        self.enabled = enabled

    @property
    def prompt(self) -> str:
        """Resolve prompt text whether provided as a string or a PromptStore."""
        if hasattr(self._prompt, "get"):
            return self._prompt.get("guardrail")
        return str(self._prompt)

    @prompt.setter
    def prompt(self, value: str | PromptStore) -> None:
        self._prompt = value

    def check(self, text: str) -> GuardrailResult:
        """Check if the submitted text is appropriate for verification.

        Args:
            text: The normalized text to classify

        Returns:
            GuardrailResult indicating whether the content is allowed
            and, if not, why it was rejected
        """
        if not self.enabled:
            return GuardrailResult.pass_()

        if not text or not text.strip():
            # Empty text is handled elsewhere (text_evidence node)
            return GuardrailResult.pass_()

        try:
            return self._classify(text)
        except Exception:  # noqa: BLE001
            # On any failure, allow the content through.
            # The guardrail is a safety filter, not a hard gate.
            # A broken guardrail should not block legitimate verification.
            return GuardrailResult.pass_()

    def _classify(self, text: str) -> GuardrailResult:
        """Perform LLM-based classification of the text."""
        from src.application.interfaces import Message

        messages: list[Message] = [
            {"role": "system", "content": self.prompt},
            {"role": "user", "content": text},
        ]

        try:
            result = self.llm.complete_structured(messages, GuardrailClassification)
        except Exception:  # noqa: BLE001
            # Model failure means we cannot classify; allow through
            return GuardrailResult.pass_()

        if result.is_appropriate:
            return GuardrailResult.pass_()

        # Map the string category to enum
        category_str = result.rejection_category or "off_topic"
        try:
            category = RejectionCategory(category_str.lower())
        except ValueError:
            category = RejectionCategory.OFF_TOPIC

        return GuardrailResult.reject(
            category=category,
            reason=result.reason or "Content is not appropriate for verification.",
        )
