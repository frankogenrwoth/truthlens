"""Abstract ports — the contracts infrastructure must satisfy.

The application layer depends on these `Protocol`s, never on concrete
implementations. Infrastructure modules implement them; the container
decides which implementation to inject.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, TypeVar, runtime_checkable

from src.application.agent import AgentMessage, ModelTurn, ToolSpec
from src.domain.interaction import Answer, Question
from src.domain.models import (
    CorpusDocument,
    HistoricalCaseMatch,
    Investigation,
    RetrievalMode,
    WebSearchResponse,
)

T = TypeVar("T")

Message = dict[str, str]

# Metadata keys a corpus source must carry in its `[{metadata ... }]` header.
# The indexer prompts for any of these that are missing (via MetadataPrompter).
REQUIRED_METADATA_KEYS = (
    "source_id",
    "title",
    "source_org",
    "source_url",
    "published",
    "document_type",
    "corpus_area",
    "rag_role",
)

# Example values shown when prompting for a missing key.
METADATA_KEY_HINTS = {
    "source_id": "TL-100",
    "title": "Coffee Exports in Uganda",
    "source_org": "Uganda Coffee Development Authority",
    "source_url": "https://...",
    "published": "2026-06-30",
    "document_type": "official notice",
    "corpus_area": "education",
    "rag_role": "current evidence",
}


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

    def complete_with_tools(
        self,
        messages: list[AgentMessage],
        *,
        tools: list[ToolSpec],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ModelTurn:
        """Return one turn that may request tool calls.

        The agent loop reads a returned turn with no tool calls as the
        model's final answer, so implementations must not fabricate tool
        requests to fill the turn out.
        """
        ...


@runtime_checkable
class PromptStore(Protocol):
    """Port for fetching versioned prompt templates by name."""

    def get(self, name: str) -> str: ...


@runtime_checkable
class SearchPort(Protocol):
    """Port for open-web search (e.g. Tavily)."""

    def search(
        self,
        query: str,
        *,
        search_depth: str = "advanced",
        max_results: int = 5,
        include_answer: bool | str = "basic",
    ) -> WebSearchResponse: ...


@runtime_checkable
class ClaimAnalysisWorkflow(Protocol):
    """Port for the claim-verification workflow executed by the agent.

    Implementations (e.g. a LangGraph pipeline adapter) orchestrate the
    investigation and return the completed `domain.Investigation`. The
    application layer depends on this port and never on LangChain/LangGraph.
    """

    def run(
        self,
        claim: str,
        *,
        mode: RetrievalMode = RetrievalMode.GROUNDED,
    ) -> Investigation: ...


@runtime_checkable
class CorpusReader(Protocol):
    """Port for discovering and reading corpus markdown sources."""

    def discover(self, corpus_dir: Path) -> list[CorpusDocument]: ...

    def save_metadata(
        self, corpus_dir: Path, relative_path: str, metadata: dict[str, str]
    ) -> str:
        """Rewrite the source file's header with `metadata`; return new content."""
        ...


@runtime_checkable
class MetadataPrompter(Protocol):
    """Port for interactively collecting missing source metadata.

    Indexing uses this to fill required metadata keys absent from a source's
    `[{metadata ... }]` header. Implementations return the user's value, or an
    empty string when the user declines (or the environment is non-interactive).
    """

    def prompt(self, source: str, key: str, hint: str = "") -> str: ...


@runtime_checkable
class UserInteractionPort(Protocol):
    """Port for asking the operator a question while a run is in flight.

    Implementations decide *how* the question reaches a person — a
    console prompt, an API round-trip — and return a validated
    `domain.Answer`. Implementations own the re-prompt policy: if the raw
    response cannot be parsed against the question's kind, they ask again
    rather than returning an unusable answer.

    Approval gates use this same port, so an interactive caller is asked
    for permission while a non-interactive one is assumed to have consented
    (`Answer.auto` records that).
    """

    def ask(self, question: Question) -> Answer: ...

    def present(self, payload: dict[str, Any]) -> None:
        """Display a question the workflow is suspended on.

        Called by the run loop between the graph suspending and the answer
        being collected. Implementations that cannot reach a person (an
        API-mediated one) may do nothing here and return from `collect`
        without suspending at all.
        """
        ...

    def collect(self) -> str:
        """Read one raw answer for the question last passed to `present`.

        Returns the operator's line. `""` means they pressed Enter (which
        resolves the question's default); implementations that lose the
        operator mid-prompt (EOF, dead terminal) return the `NO_ANSWER`
        sentinel instead, so "no answer" is never mistaken for "yes".
        """
        ...


@runtime_checkable
class InvestigationStore(Protocol):
    """Port for persisting completed investigations (the side-effect tool).

    `save` changes external state, so callers gate it behind storage approval.
    Memory reuse is a separate, explicit operator decision; storage approval
    never grants it.
    """

    def save(self, investigation: Investigation) -> str:
        """Persist a case; previously deleted investigation IDs are rejected."""
        ...

    def get(self, record_id: str) -> Investigation | None: ...

    def list(self, *, limit: int = 50) -> list[Investigation]: ...

    def list_memory_candidates(self, *, now: datetime | None = None) -> list[Investigation]:
        """Return at most five consented, unexpired cases for contextual reuse."""
        ...

    def search_memory_cases(
        self, claim_text: str, *, now: datetime | None = None
    ) -> list[HistoricalCaseMatch]:
        """Rank all eligible claims; return at most five contextual leads.

        Order by distinct keyword overlap, newest UTC creation time, then ID.
        Historical matches never establish the truth of the submitted claim.
        """
        ...

    def delete(self, record_id: str) -> bool:
        """Delete and protect this case's ID; false when the record is absent."""
        ...

    def cleanup_expired(self, *, now: datetime | None = None) -> int:
        """Explicitly delete provably expired cases; retain ambiguous timestamps."""
        ...

    def set_memory_reuse_permission(self, record_id: str, *, allowed: bool) -> bool:
        """Grant/revoke case reuse without changing its payload; false if absent."""
        ...


@runtime_checkable
class Chunker(Protocol):
    """Port for splitting source text into embeddable chunks."""

    def chunk(self, text: str) -> list[str]: ...


@runtime_checkable
class Embedder(Protocol):
    """Port for any model producing text embeddings.

    Implementations expose the model name and dimensions they embed with so
    the indexer can record and guard against embedding-space drift.
    """

    model: str
    dimensions: int | None

    def embed_many(self, texts: list[str]) -> list[list[float]]: ...


@runtime_checkable
class VectorStore(Protocol):
    """Port for persisting chunk text + embeddings and index metadata.

    Implementations are expected to be openable/closeable so the usecase can
    bound the write transaction (e.g. `SqliteEmbeddingStore` as a context
    manager).
    """

    def open(self) -> None: ...

    def close(self) -> None: ...

    def get_meta(self) -> dict[str, str]: ...

    def file_hashes(self) -> dict[str, str]: ...

    def replace_source(
        self,
        *,
        source: str,
        content_hash: str,
        rows: list[dict[str, Any]],
        model: str,
        dimensions: int,
        indexed_at: str,
        metadata: dict[str, str],
        original_text: str,
    ) -> int: ...

    def begin_source(
        self,
        *,
        source: str,
        content_hash: str,
        indexed_at: str,
        metadata: dict[str, str],
        original_text: str,
        clear: bool = True,
    ) -> None: ...

    def source_progress(self, source: str) -> dict | None: ...

    def append_chunk(
        self,
        *,
        source: str,
        chunk_index: int,
        text: str,
        embedding: list[float],
        model: str,
        dimensions: int,
        indexed_at: str,
        heading_path: str = "",
    ) -> None: ...

    def finalize_source(self, *, source: str, content_hash: str) -> None: ...

    def delete_sources_not_in(self, sources: set[str]) -> int: ...

    def get_source(self, source: str) -> dict[str, Any] | None: ...

    def set_meta(self, **values: Any) -> None: ...

    def count(self) -> int: ...


@runtime_checkable
class CorpusPort(Protocol):
    """Port for retrieving grounded evidence from the controlled corpus."""

    def search(
        self,
        query: str,
        top_k: int = 5,
    ) -> list[dict[str, object]]: ...

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
    ) -> list[dict[str, object]]: ...

    def build_context(
        self,
        query: str,
        top_k: int = 5,
    ) -> str: ...

