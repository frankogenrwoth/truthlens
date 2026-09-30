"""Concrete web-search implementations.

- `TavilySearchClient` — live Tavily API client (`tavily-python`).
- `MockSearchClient` — offline stub for development/tests when no API key
  is configured.
"""

from __future__ import annotations

from src.domain.models import WebSearchResponse, WebSearchResult


class TavilySearchClient:
    """SearchPort backed by the Tavily web search API."""

    def __init__(
        self,
        *,
        api_key: str,
        default_depth: str = "advanced",
        max_results: int = 5,
        include_answer: bool | str = "basic",
    ) -> None:
        if not api_key:
            raise ValueError("api_key is required to initialise TavilySearchClient")

        from tavily import TavilyClient

        self._client = TavilyClient(api_key)
        self._default_depth = default_depth
        self._max_results = max_results
        self._include_answer = include_answer

    def search(
        self,
        query: str,
        *,
        search_depth: str | None = None,
        max_results: int | None = None,
        include_answer: bool | str | None = None,
    ) -> WebSearchResponse:
        """Run a Tavily search and return answer + result hits.

        ``include_answer`` mirrors Tavily's flag (``True`` / ``"basic"`` /
        ``"advanced"``). Defaults to the client-configured value.
        """
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string")

        cleaned = query.strip()
        response = self._client.search(
            query=cleaned,
            search_depth=search_depth or self._default_depth,
            max_results=max_results or self._max_results,
            include_answer=(
                self._include_answer
                if include_answer is None
                else include_answer
            ),
        )
        payload = response if isinstance(response, dict) else {}
        results = payload.get("results") or []

        mapped: list[WebSearchResult] = []
        for item in results:
            url = (item.get("url") or "").strip()
            if not url:
                continue
            mapped.append(
                WebSearchResult(
                    title=(item.get("title") or "").strip() or url,
                    url=url,
                    content=(item.get("content") or "").strip(),
                    score=float(item.get("score") or 0.0),
                    published_date=item.get("published_date"),
                    favicon=item.get("favicon"),
                    result_id=item.get("id"),
                )
            )

        answer = payload.get("answer")
        return WebSearchResponse(
            query=str(payload.get("query") or cleaned),
            answer=(str(answer).strip() if answer else None),
            results=mapped,
            response_time=(
                float(payload["response_time"])
                if payload.get("response_time") is not None
                else None
            ),
            request_id=payload.get("request_id"),
        )


class MockSearchClient:
    """Offline SearchPort that returns an empty web-search response."""

    def search(
        self,
        query: str,
        *,
        search_depth: str | None = None,
        max_results: int | None = None,
        include_answer: bool | str | None = None,
    ) -> WebSearchResponse:
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string")
        return WebSearchResponse(query=query.strip(), answer=None, results=[])
