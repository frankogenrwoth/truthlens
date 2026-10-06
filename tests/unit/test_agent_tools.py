"""Unit tests for the agent's tools: specs, dispatch, and the critic.

Covers the three things that decide whether the agent loop is safe:

1. which tools a mode exposes (permissions must narrow, never widen);
2. what happens when a tool is called that the mode denied, or that does
   not exist at all;
3. that a failing tool returns a readable payload instead of raising, so
   one provider outage cannot abort an investigation.

No network, no real corpus: the gateway is stubbed.
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from src.domain.models import RetrievalMode, WebSearchResponse, WebSearchResult
from src.domain.permissions import AgentExecutionContext, ToolPermissions
from src.infrastructure.pipeline.agent_tools import (
    CRITIC_UNAVAILABLE,
    TOOL_CRITIC,
    TOOL_QUERY_CORPUS,
    TOOL_QUERY_WEB,
    Critic,
    CriticReport,
    build_tool_handlers,
    build_tool_specs,
    corpus_result,
    evidence_summary,
    tool_error,
    web_result,
)
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway


class _StubCorpus:
    def __init__(self, hits: list[dict[str, Any]] | None = None) -> None:
        self.hits = hits if hits is not None else []
        self.calls: list[tuple[str, int]] = []

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        self.calls.append((query, top_k))
        return self.hits


class _StubSearch:
    def __init__(self, response: WebSearchResponse | None = None) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def search(self, query: str, **kwargs: Any) -> WebSearchResponse:
        self.calls.append({"query": query, **kwargs})
        return self.response or WebSearchResponse(query=query, results=[])


class _ExplodingCorpus:
    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        raise RuntimeError("embedding store unreachable")


class _MalformedSearch:
    """A search client whose *mapper* raises, not its transport.

    `TavilySearchClient` has three known unguarded payload shapes (see the
    `test_GAP_*` cases in `test_tool_invocation.py`). They raise from inside
    `.search()`, so they reach the handler as an ordinary fault and must be
    contained exactly like a timeout.
    """

    def search(self, query: str, **_: Any) -> WebSearchResponse:
        raise ValueError("could not convert string to float: 'high'")


def _gateway(corpus: Any = None, search: Any = None) -> ToolGateway:
    return ToolGateway(
        search=search if search is not None else _StubSearch(),
        corpus=corpus if corpus is not None else _StubCorpus(),
    )


def _handlers(
    *,
    mode: RetrievalMode = RetrievalMode.GROUNDED,
    corpus: Any = None,
    search: Any = None,
    critic: Critic | None = None,
) -> dict[str, Any]:
    return build_tool_handlers(
        _gateway(corpus=corpus, search=search),
        execution_context=AgentExecutionContext(mode=mode),
        claim="Museveni is over 90.",
        critic=critic,
    )


# --- which tools a mode exposes -----------------------------------------


class ToolSpecSelectionTest(unittest.TestCase):
    def _names(self, mode: RetrievalMode, allowed: list[str] | None = None) -> list[str]:
        return [
            spec.name
            for spec in build_tool_specs(
                ToolPermissions.for_mode(mode), allowed=allowed
            )
        ]

    def test_grounded_mode_exposes_both_retrieval_tools_and_the_critic(self) -> None:
        self.assertEqual(
            self._names(RetrievalMode.GROUNDED),
            [TOOL_QUERY_CORPUS, TOOL_QUERY_WEB, TOOL_CRITIC],
        )

    def test_corpus_only_never_offers_web_search(self) -> None:
        self.assertEqual(
            self._names(RetrievalMode.CORPUS_ONLY), [TOOL_QUERY_CORPUS, TOOL_CRITIC]
        )

    def test_ungrounded_never_offers_the_corpus(self) -> None:
        self.assertEqual(
            self._names(RetrievalMode.UNGROUNDED), [TOOL_QUERY_WEB, TOOL_CRITIC]
        )

    def test_the_critic_is_available_in_every_mode(self) -> None:
        # Judging evidence already in hand retrieves nothing, so mode
        # permissions do not restrict it.
        for mode in RetrievalMode:
            self.assertIn(TOOL_CRITIC, self._names(mode))

    def test_every_spec_declares_a_json_schema(self) -> None:
        for spec in build_tool_specs(ToolPermissions(web_search=True, corpus_search=True)):
            self.assertEqual(spec.parameters.get("type"), "object")
            self.assertIn("properties", spec.parameters)

    def test_the_retrieval_tools_require_a_query(self) -> None:
        specs = {spec.name: spec for spec in build_tool_specs(
            ToolPermissions(web_search=True, corpus_search=True)
        )}
        self.assertEqual(specs[TOOL_QUERY_CORPUS].parameters["required"], ["query"])
        self.assertEqual(specs[TOOL_QUERY_WEB].parameters["required"], ["query"])

    def test_the_allowed_list_can_narrow_the_catalogue(self) -> None:
        # An operator restricting a run to web only drops the corpus and
        # the critic along with it — the list narrows everything.
        self.assertEqual(
            self._names(RetrievalMode.GROUNDED, allowed=[TOOL_QUERY_WEB]),
            [TOOL_QUERY_WEB],
        )

    def test_the_allowed_list_keeps_the_critic_when_named(self) -> None:
        self.assertEqual(
            self._names(RetrievalMode.GROUNDED, allowed=[TOOL_QUERY_CORPUS, TOOL_CRITIC]),
            [TOOL_QUERY_CORPUS, TOOL_CRITIC],
        )

    def test_the_allowed_list_cannot_widen_the_mode(self) -> None:
        # Naming a denied tool in the allow-list must not grant it.
        self.assertNotIn(
            TOOL_QUERY_WEB,
            self._names(RetrievalMode.CORPUS_ONLY, allowed=[TOOL_QUERY_WEB]),
        )

    def test_an_empty_allowed_list_exposes_nothing(self) -> None:
        self.assertEqual(self._names(RetrievalMode.GROUNDED, allowed=[]), [])


# --- dispatch ------------------------------------------------------------


class DispatchTest(unittest.TestCase):
    def test_query_corpus_reaches_the_gateway_and_returns_hits(self) -> None:
        corpus = _StubCorpus([{"title": "Constitution", "source": "c.md", "text": "Article 5."}])
        payload = json.loads(_handlers(corpus=corpus)[TOOL_QUERY_CORPUS]({"query": "capital"}))
        self.assertEqual(payload["hits"][0]["title"], "Constitution")
        self.assertEqual(corpus.calls, [("capital", 5)])

    def test_query_corpus_forwards_top_k(self) -> None:
        corpus = _StubCorpus()
        _handlers(corpus=corpus)[TOOL_QUERY_CORPUS]({"query": "capital", "top_k": 2})
        self.assertEqual(corpus.calls, [("capital", 2)])

    def test_query_web_returns_the_answer_and_the_results(self) -> None:
        search = _StubSearch(
            WebSearchResponse(
                query="museveni age",
                answer="He was born in 1944.",
                results=[
                    WebSearchResult(title="Bio", url="https://x/1", content="1944.", score=0.9)
                ],
            )
        )
        payload = json.loads(_handlers(search=search)[TOOL_QUERY_WEB]({"query": "museveni age"}))
        self.assertEqual(payload["answer"], "He was born in 1944.")
        self.assertEqual(payload["results"][0]["url"], "https://x/1")

    def test_an_empty_query_is_refused_without_reaching_the_provider(self) -> None:
        corpus = _StubCorpus()
        payload = json.loads(_handlers(corpus=corpus)[TOOL_QUERY_CORPUS]({"query": "  "}))
        self.assertIn("error", payload)
        self.assertEqual(corpus.calls, [])

    def test_missing_arguments_are_refused_rather_than_crashing(self) -> None:
        payload = json.loads(_handlers()[TOOL_QUERY_WEB]({}))
        self.assertIn("error", payload)

    def test_a_denied_tool_raises_from_the_gateway(self) -> None:
        # Defense in depth: the tool is not even offered, and if it is
        # called anyway the gateway still refuses loudly.
        with self.assertRaises(PermissionError):
            _handlers(mode=RetrievalMode.CORPUS_ONLY)[TOOL_QUERY_WEB]({"query": "x"})

    def test_a_transport_failure_does_not_abort_the_run(self) -> None:
        payload = json.loads(
            _handlers(corpus=_ExplodingCorpus())[TOOL_QUERY_CORPUS]({"query": "x"})
        )
        self.assertIn("error", payload)
        self.assertIn("unreachable", payload["error"])

    def test_a_malformed_provider_payload_is_contained_too(self) -> None:
        # The mapper's unguarded shapes raise from inside `.search()`.
        # Containment must not depend on *where* the exception came from.
        payload = json.loads(
            _handlers(search=_MalformedSearch())[TOOL_QUERY_WEB]({"query": "x"})
        )
        self.assertIn("error", payload)
        self.assertIn("high", payload["error"])

    def test_no_hits_is_a_readable_empty_answer_not_an_error(self) -> None:
        payload = json.loads(_handlers(corpus=_StubCorpus([]))[TOOL_QUERY_CORPUS]({"query": "x"}))
        self.assertEqual(payload["hits"], [])
        self.assertNotIn("error", payload)

    def test_the_dispatch_table_covers_exactly_the_three_tools(self) -> None:
        self.assertEqual(
            set(_handlers()), {TOOL_QUERY_CORPUS, TOOL_QUERY_WEB, TOOL_CRITIC}
        )


# --- result rendering ----------------------------------------------------


class ResultRenderingTest(unittest.TestCase):
    def test_corpus_hits_are_truncated_to_stay_bounded(self) -> None:
        payload = json.loads(
            corpus_result([{"title": "T", "source": "s", "text": "x" * 5000}], limit=100)
        )
        self.assertLessEqual(len(payload["hits"][0]["text"]), 100)

    def test_a_truncated_excerpt_is_marked_as_such(self) -> None:
        payload = json.loads(corpus_result([{"text": "x" * 500}], limit=100))
        self.assertTrue(payload["hits"][0]["text"].endswith("..."))

    def test_short_text_is_left_intact(self) -> None:
        payload = json.loads(corpus_result([{"text": "short enough"}], limit=100))
        self.assertEqual(payload["hits"][0]["text"], "short enough")

    def test_newlines_are_collapsed_so_a_hit_stays_on_one_line(self) -> None:
        payload = json.loads(corpus_result([{"text": "a\n\nb\tc"}], limit=100))
        self.assertEqual(payload["hits"][0]["text"], "a b c")

    def test_scores_are_rounded_for_the_model(self) -> None:
        payload = json.loads(corpus_result([{"score": 0.87654321}]))
        self.assertEqual(payload["hits"][0]["score"], 0.877)

    def test_web_results_render_with_their_urls(self) -> None:
        payload = json.loads(web_result(None, [{"title": "A", "url": "https://x/1"}]))
        self.assertEqual(payload["results"][0]["url"], "https://x/1")
        self.assertIsNone(payload["answer"])

    def test_an_empty_web_response_explains_itself(self) -> None:
        payload = json.loads(web_result(None, []))
        self.assertIn("note", payload)

    def test_the_error_payload_is_readable_json(self) -> None:
        self.assertEqual(json.loads(tool_error("boom"))["error"], "boom")

    def test_no_evidence_says_so_to_the_critic(self) -> None:
        self.assertIn("no evidence gathered", evidence_summary([]))

    def test_evidence_summary_tags_each_source(self) -> None:
        summary = evidence_summary([{"source": "corpus/p.md", "text": "Article 5."}])
        self.assertIn("[corpus/p.md]", summary)


# --- the critic ---------------------------------------------------------


class _ScriptedStructuredLLM:
    """An LLMPort whose `complete_structured` returns a fixed payload.

    `MockLLMClient` honours JSON embedded in the last *user message*, which
    is the extractor/verdict convention but not the critic's — the critic
    sends a formatted prompt and reads the model's reply. So the critic
    tests need a double that returns the reply directly.
    """

    model = "scripted"

    def __init__(self, **fields: Any) -> None:
        self.fields = fields

    def complete_structured(self, messages: Any, response_model: Any, **kw: Any) -> Any:
        return response_model(**self.fields)


class CriticTest(unittest.TestCase):
    def _critic(self, llm: Any) -> Critic:
        return Critic(llm, PromptLoader())

    def test_it_reads_a_structured_sufficiency_judgement(self) -> None:
        report = self._critic(
            _ScriptedStructuredLLM(sufficient=True, gaps=[], next_query_hint="")
        ).review("claim", "reasoning", "evidence")
        self.assertTrue(report.sufficient)
        self.assertEqual(report.gaps, [])

    def test_it_reports_gaps_and_a_next_query(self) -> None:
        report = self._critic(
            _ScriptedStructuredLLM(
                sufficient=False,
                gaps=["no date of birth"],
                next_query_hint="museveni date of birth",
                confidence_in_evidence=0.3,
            )
        ).review("claim", "reasoning", "evidence")
        self.assertFalse(report.sufficient)
        self.assertEqual(report.gaps, ["no date of birth"])
        self.assertEqual(report.next_query_hint, "museveni date of birth")
        self.assertEqual(report.confidence_in_evidence, 0.3)

    def test_it_is_shown_the_claim_and_the_evidence(self) -> None:
        seen: list[Any] = []

        class _Capturing(_ScriptedStructuredLLM):
            def complete_structured(self, messages: Any, response_model: Any, **kw: Any) -> Any:
                seen.extend(messages)
                return response_model(sufficient=True)

        self._critic(_Capturing()).review("Kampala is capital", "thinking", "Article 5")
        rendered = " ".join(str(message["content"]) for message in seen)
        self.assertIn("Kampala is capital", rendered)
        self.assertIn("Article 5", rendered)
        self.assertIn("thinking", rendered)

    def test_absent_evidence_is_stated_to_the_critic(self) -> None:
        seen: list[Any] = []

        class _Capturing(_ScriptedStructuredLLM):
            def complete_structured(self, messages: Any, response_model: Any, **kw: Any) -> Any:
                seen.extend(messages)
                return response_model(sufficient=False)

        self._critic(_Capturing()).review("claim", "reasoning", "")
        self.assertIn("(none retrieved)", " ".join(str(m["content"]) for m in seen))

    def test_an_unreachable_model_fails_open_on_sufficiency(self) -> None:
        class _Broken:
            model = "broken"

            def complete_structured(self, *a: Any, **k: Any) -> Any:
                raise RuntimeError("provider down")

        report = self._critic(_Broken()).review("claim", "reasoning", "evidence")
        self.assertFalse(report.sufficient)
        self.assertTrue(report.gaps)

    def test_a_missing_critic_prompt_is_a_failure_not_a_crash(self) -> None:
        class _NoPrompts:
            def get(self, name: str) -> str:
                raise KeyError(name)

        report = self._critic(_NoPrompts()).review("claim", "reasoning", "evidence")
        self.assertFalse(report.sufficient)

    def test_an_unreachable_critic_never_reads_as_sufficient(self) -> None:
        # The failure mode that matters: a model outage must not end every
        # investigation early with a confident verdict.
        self.assertFalse(CRITIC_UNAVAILABLE.sufficient)

    def test_the_report_renders_as_a_tool_payload(self) -> None:
        payload = CriticReport(
            sufficient=False, gaps=["a"], next_query_hint="b", confidence_in_evidence=0.4
        ).as_tool_result()
        self.assertEqual(payload["gaps"], ["a"])
        self.assertEqual(payload["next_query_hint"], "b")

    def test_the_critic_is_dispatchable_and_returns_json(self) -> None:
        critic = Critic(_ScriptedStructuredLLM(sufficient=True), PromptLoader())
        payload = json.loads(
            _handlers(critic=critic)[TOOL_CRITIC](
                {"reasoning": "r", "claim": "c", "evidence_summary": "e"}
            )
        )
        self.assertTrue(payload["sufficient"])

    def test_the_critic_survives_an_empty_call(self) -> None:
        payload = json.loads(_handlers(critic=None)[TOOL_CRITIC]({}))
        self.assertFalse(payload["sufficient"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
