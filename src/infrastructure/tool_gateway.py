"""Tool gateway — authorized access to retrieval capabilities.

The pipeline only registers tools permitted by `RetrievalMode`, and this
gateway re-checks permissions at call time so unauthorized invocation fails
loudly even if a tool is wired by mistake.
"""

from __future__ import annotations

from typing import Any

from src.application.interfaces import SearchPort
from src.domain.models import WebSearchResponse
from src.domain.permissions import AgentExecutionContext


class ToolGateway:
    """Enforces mode-derived permissions before invoking retrieval ports."""

    def __init__(self, *, search: SearchPort, corpus: Any) -> None:
        self._search = search
        self._corpus = corpus

    def execute_web_search(
        self,
        context: AgentExecutionContext,
        query: str,
        *,
        search_depth: str = "advanced",
        max_results: int = 5,
        include_answer: bool | str = "basic",
    ) -> WebSearchResponse:
        if not context.permissions.web_search:
            raise PermissionError(
                f"web search is not permitted in mode {context.mode.value!r}"
            )
        return self._search.search(
            query,
            search_depth=search_depth,
            max_results=max_results,
            include_answer=include_answer,
        )

    def execute_corpus_search(
        self,
        context: AgentExecutionContext,
        query: str,
        *,
        top_k: int = 5,
    ) -> list[dict[str, object]]:
        if not context.permissions.corpus_search:
            raise PermissionError(
                f"corpus search is not permitted in mode {context.mode.value!r}"
            )
        return self._corpus.search(query, top_k=top_k)
