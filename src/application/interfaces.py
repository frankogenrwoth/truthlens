"""Abstract ports — the contracts infrastructure must satisfy.

The application layer depends on these `Protocol`s, never on concrete
implementations. Infrastructure modules implement them; the container
decides which implementation to inject.
"""

from __future__ import annotations

from typing import Protocol, TypeVar, runtime_checkable

from src.domain.models import Investigation

T = TypeVar("T")

Message = dict[str, str]


@runtime_checkable
class LLMPort(Protocol):
    """Port for any chat-capable language-model client.

    Implementations are provider-agnostic: the OpenAI-compatible client
    talks to Gemini through the OpenAI interface — the rest of the
    application never sees which provider is behind the port.
    """

    model: str

    def complete_text(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str: ...

    def complete_structured(
        self,
        messages: list[Message],
        response_model: type[T],
        *,
        temperature: float | None = None,
    ) -> T: ...


@runtime_checkable
class PromptStore(Protocol):
    """Port for fetching versioned prompt templates by name."""

    def get(self, name: str) -> str: ...


@runtime_checkable
class ClaimAnalysisWorkflow(Protocol):
    """Port for the claim-verification workflow executed by the agent.

    Implementations (e.g. a LangGraph pipeline adapter) orchestrate the
    investigation and return the completed `domain.Investigation`. The
    application layer depends on this port and never on LangChain/LangGraph.
    """

    def run(self, claim: str) -> Investigation: ...