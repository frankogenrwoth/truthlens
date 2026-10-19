"""Concrete web-search implementations.

- `TavilySearchClient` — live Tavily API client (`tavily-python`).
- `MockSearchClient` — offline stub for development/tests when no API key
  is configured.
"""

from __future__ import annotations

import math
from urllib.parse import urlsplit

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
        raw_results = payload.get("results")
        results = [] if raw_results is None else raw_results
        if not isinstance(results, list):
            raise ValueError("search results must be a list")

        mapped = [hit for item in results if (hit := _map_result(item)) is not None]

        answer = payload.get("answer")
        query_value = payload.get("query")
        request_id = payload.get("request_id")
        return WebSearchResponse(
            query=query_value if isinstance(query_value, str) and query_value else cleaned,
            answer=(answer.strip() or None) if isinstance(answer, str) else None,
            results=mapped,
            response_time=_finite_number(payload.get("response_time")),
            request_id=request_id if isinstance(request_id, str) else None,
        )


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _map_result(item: object) -> WebSearchResult | None:
    """Reject an uncitable/malformed item without losing its valid siblings."""
    if not isinstance(item, dict):
        return None
    url = item.get("url")
    if not isinstance(url, str):
        return None
    url = url.strip()
    if any(character.isspace() or ord(character) < 32 or ord(character) == 127 for character in url):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        parsed.port  # Validate a supplied port without resolving or fetching the URL.
    except ValueError:
        return None
    title, content = item.get("title"), item.get("content")
    if any(value is not None and not isinstance(value, str) for value in (title, content)):
        return None
    if any(item.get(key) is not None and not isinstance(item[key], str)
           for key in ("published_date", "favicon", "id")):
        return None
    score = 0.0 if item.get("score") is None else _finite_number(item["score"])
    if score is None:
        return None
    return WebSearchResult(
        title=(title or "").strip() or url,
        url=url,
        content=(content or "").strip(),
        score=score,
        published_date=item.get("published_date"),
        favicon=item.get("favicon"),
        result_id=item.get("id"),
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
