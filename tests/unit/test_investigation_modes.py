"""Unit tests for investigation mode graph selection and tool permissions."""

from __future__ import annotations

import unittest
from typing import Any

from src.adapters.langchain_text_adapter import LangChainTextAdapter
from src.application.agent import ModelTurn, ToolCall
from src.domain.models import RetrievalMode, WebSearchResponse, WebSearchResult
from src.domain.permissions import AgentExecutionContext, ToolPermissions
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway

#: A model that always asks for both retrieval tools before answering, so
#: the mode — not the model — decides which one actually runs.
_ASKS_FOR_EVERYTHING = [
    ModelTurn(tool_calls=[ToolCall(id="c1", name="query_corpus", arguments={"query": "Kampala"})]),
    ModelTurn(tool_calls=[ToolCall(id="w1", name="query_web", arguments={"query": "Kampala"})]),
    ModelTurn(
        content=(
            '{"category": "supported", "confidence": 0.9,'
            ' "assessment": "Both sources name Kampala as the capital."}'
        )
    ),
]


class _ScriptedPipelineLLM:
    """An `LLMPort` that drives the whole pipeline deterministically.

    Dispatches on the requested schema, which is clearer than a single
    replay queue: the extractor, the critic and the summary each have
    their own response and none of them can consume another's turn.
    """

    model = "scripted-pipeline"

    def __init__(self, *, claims: list[dict[str, Any]] | None = None) -> None:
        self.claims = claims if claims is not None else [
            {"text": "Kampala is the capital", "source_span": "Kampala is the capital"}
        ]
        self.turns = 0

    def complete_structured(
        self, messages: Any, response_model: Any, **_: Any
    ) -> Any:
        name = response_model.__name__
        if name == "ClaimExtractionModel":
            return response_model(claims=[dict(item) for item in self.claims])
        if name == "SummaryModel":
            return response_model(summary="The text is accurate.")
        # The critic: "yes, that is enough" — advisory, so it does not
        # change how the loop stops.
        return response_model(sufficient=True, gaps=[], next_query_hint="")

    def complete_with_tools(
        self, messages: Any, *, tools: Any, **_: Any
    ) -> ModelTurn:
        index = min(self.turns, len(_ASKS_FOR_EVERYTHING) - 1)
        self.turns += 1
        return _ASKS_FOR_EVERYTHING[index]

    def complete_text(self, messages: Any) -> str:  # pragma: no cover - unused
        return ""


def _greedy_agent() -> _ScriptedPipelineLLM:
    return _ScriptedPipelineLLM()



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
    """The mode decides which tools the agent is offered.

    The graph is now the same shape in every mode — retrieval is
    model-driven rather than a fixed chain of nodes — so the mode's job
    narrowed to one thing: which tools appear in the catalogue the model
    sees. These tests script a model that asks for *both* retrieval
    tools and assert on what actually reached each provider, which is the
    outcome that matters.
    """

    def _adapter(self) -> tuple[LangChainTextAdapter, _TrackingRetriever, _TrackingSearch]:
        retriever = _TrackingRetriever()
        search = _TrackingSearch()
        return (
            LangChainTextAdapter(
                llm=_greedy_agent(),
                prompts=PromptLoader(),
                tools=ToolGateway(search=search, corpus=retriever),
            ),
            retriever,
            search,
        )

    def test_grounded_uses_corpus_and_web(self) -> None:
        adapter, retriever, search = self._adapter()
        inv = adapter.run("Kampala is the capital", mode=RetrievalMode.GROUNDED)
        self.assertEqual(inv.mode, RetrievalMode.GROUNDED)
        self.assertEqual(retriever.calls, 1)
        self.assertEqual(search.calls, 1)
        sources = {item.source for item in inv.evidence}
        self.assertIn("corpus/demo.md", sources)
        self.assertIn("web_search", sources)

    def test_ungrounded_skips_corpus(self) -> None:
        adapter, retriever, search = self._adapter()
        inv = adapter.run("Kampala is the capital", mode=RetrievalMode.UNGROUNDED)
        self.assertEqual(inv.mode, RetrievalMode.UNGROUNDED)
        self.assertEqual(retriever.calls, 0)
        self.assertEqual(search.calls, 1)
        self.assertTrue(all(item.source == "web_search" for item in inv.evidence))

    def test_corpus_only_skips_web(self) -> None:
        adapter, retriever, search = self._adapter()
        inv = adapter.run("Kampala is the capital", mode=RetrievalMode.CORPUS_ONLY)
        self.assertEqual(inv.mode, RetrievalMode.CORPUS_ONLY)
        self.assertEqual(retriever.calls, 1)
        self.assertEqual(search.calls, 0)
        self.assertTrue(all(item.source != "web_search" for item in inv.evidence))

    def test_a_denied_tool_call_is_refused_rather_than_dispatched(self) -> None:
        # The scripted model asks for query_web in every mode. In
        # corpus-only it must be refused in the transcript, not silently
        # ignored — a reader of the trace should see why nothing came
        # back from the web.
        adapter, _, search = self._adapter()
        inv = adapter.run("Kampala is the capital", mode=RetrievalMode.CORPUS_ONLY)
        self.assertEqual(search.calls, 0)
        refusals = [
            call
            for claim_verdict in inv.claim_verdicts
            for call in claim_verdict.tool_calls
            if call["name"] == "query_web" and not call["ok"]
        ]
        self.assertTrue(refusals)
        self.assertIn("not available", refusals[0]["error"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
