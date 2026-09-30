"""Unit tests for investigation mode graph selection and tool permissions."""

from __future__ import annotations

import unittest

from src.adapters.langchain_text_adapter import LangChainTextAdapter
from src.domain.models import RetrievalMode, WebSearchResponse, WebSearchResult
from src.domain.permissions import AgentExecutionContext, ToolPermissions
from src.infrastructure.llm_client import MockLLMClient
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway


class _TrackingRetriever:
    def __init__(self) -> None:
        self.calls = 0

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        self.calls += 1
        return [
            {
                "title": "Corpus Hit",
                "source": "corpus/demo.md",
                "url": None,
                "text": f"corpus evidence for {query}",
                "score": 0.9,
                "metadata": {"title": "Corpus Hit"},
            }
        ]


class _TrackingSearch:
    def __init__(self) -> None:
        self.calls = 0

    def search(self, query: str, **_: object) -> WebSearchResponse:
        self.calls += 1
        return WebSearchResponse(
            query=query,
            answer="web answer",
            results=[
                WebSearchResult(
                    title="Web Hit",
                    url="https://example.org/web",
                    content=f"web evidence for {query}",
                    score=0.8,
                )
            ],
        )


class ToolPermissionsTest(unittest.TestCase):
    def test_permissions_matrix(self) -> None:
        self.assertEqual(
            ToolPermissions.for_mode(RetrievalMode.GROUNDED),
            ToolPermissions(web_search=True, corpus_search=True),
        )
        self.assertEqual(
            ToolPermissions.for_mode(RetrievalMode.UNGROUNDED),
            ToolPermissions(web_search=True, corpus_search=False),
        )
        self.assertEqual(
            ToolPermissions.for_mode(RetrievalMode.CORPUS_ONLY),
            ToolPermissions(web_search=False, corpus_search=True),
        )

    def test_context_derives_permissions(self) -> None:
        context = AgentExecutionContext(mode=RetrievalMode.CORPUS_ONLY)
        self.assertFalse(context.permissions.web_search)
        self.assertTrue(context.permissions.corpus_search)


class ToolGatewayTest(unittest.TestCase):
    def setUp(self) -> None:
        self.retriever = _TrackingRetriever()
        self.search = _TrackingSearch()
        self.tools = ToolGateway(search=self.search, corpus=self.retriever)

    def test_denies_web_in_corpus_only(self) -> None:
        context = AgentExecutionContext(mode=RetrievalMode.CORPUS_ONLY)
        with self.assertRaises(PermissionError):
            self.tools.execute_web_search(context, "query")
        self.assertEqual(self.search.calls, 0)

    def test_denies_corpus_in_ungrounded(self) -> None:
        context = AgentExecutionContext(mode=RetrievalMode.UNGROUNDED)
        with self.assertRaises(PermissionError):
            self.tools.execute_corpus_search(context, "query")
        self.assertEqual(self.retriever.calls, 0)

    def test_allows_both_in_grounded(self) -> None:
        context = AgentExecutionContext(mode=RetrievalMode.GROUNDED)
        self.tools.execute_web_search(context, "query")
        self.tools.execute_corpus_search(context, "query")
        self.assertEqual(self.search.calls, 1)
        self.assertEqual(self.retriever.calls, 1)


class RetrievalModePipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.retriever = _TrackingRetriever()
        self.search = _TrackingSearch()
        self.adapter = LangChainTextAdapter(
            llm=MockLLMClient(model="mock"),
            prompts=PromptLoader(),
            tools=ToolGateway(search=self.search, corpus=self.retriever),
        )

    def test_grounded_uses_corpus_and_web(self) -> None:
        inv = self.adapter.run("Kampala is the capital", mode=RetrievalMode.GROUNDED)
        self.assertEqual(inv.mode, RetrievalMode.GROUNDED)
        self.assertEqual(self.retriever.calls, 1)
        self.assertEqual(self.search.calls, 1)
        sources = {item.source for item in inv.evidence}
        self.assertIn("corpus/demo.md", sources)
        self.assertIn("web_search", sources)

    def test_ungrounded_skips_corpus(self) -> None:
        inv = self.adapter.run("Kampala is the capital", mode=RetrievalMode.UNGROUNDED)
        self.assertEqual(inv.mode, RetrievalMode.UNGROUNDED)
        self.assertEqual(self.retriever.calls, 0)
        self.assertEqual(self.search.calls, 1)
        self.assertTrue(all(item.source == "web_search" for item in inv.evidence))

    def test_corpus_only_skips_web(self) -> None:
        inv = self.adapter.run("Kampala is the capital", mode=RetrievalMode.CORPUS_ONLY)
        self.assertEqual(inv.mode, RetrievalMode.CORPUS_ONLY)
        self.assertEqual(self.retriever.calls, 1)
        self.assertEqual(self.search.calls, 0)
        self.assertTrue(all(item.source != "web_search" for item in inv.evidence))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
