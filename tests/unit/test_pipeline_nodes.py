"""Unit tests for the multi-claim pipeline nodes.

The agent loop is the part of this pipeline a model can influence most, so
it is tested from both sides: every stop condition is driven directly, and
the ways a model could *avoid* stopping are checked too.

No graph and no network — each node is called with a plain dict, which is
also what the graph does to it.
"""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import Mock

from src.application.agent import AgentMessage, ModelTurn, ToolCall
from src.config import AgentBudget
from src.domain.models import (
    RetrievalMode,
    SubClaim,
    VerdictCategory,
    WebSearchResponse,
    WebSearchResult,
)
from src.infrastructure.llm_client import MockLLMClient
from src.infrastructure.pipeline.agent_tools import Critic, CriticReport
from src.infrastructure.pipeline.nodes import (
    FANOUT_CLAIM_ID,
    FANOUT_CLAIM_SPAN,
    FANOUT_CLAIM_TEXT,
    build_analyze_claim_node,
    build_combine_verdicts_node,
    build_extract_claims_node,
    build_text_evidence_node,
)
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway

PROMPTS = PromptLoader()

ANSWER = (
    '{"category": "supported", "confidence": 0.9,'
    ' "assessment": "The sources agree with the assertion."}'
)


# --- doubles -------------------------------------------------------------


class _StubCorpus:
    def __init__(self, hits_per_query: int = 1) -> None:
        self.queries: list[str] = []
        self._hits = hits_per_query

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        self.queries.append(query)
        return [
            {
                "title": f"Corpus {index}",
                "source": "corpus/a.md",
                "url": None,
                "text": f"evidence {index} about {query}",
                "score": 0.9,
            }
            for index in range(self._hits)
        ]


class _StubSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, **_: Any) -> WebSearchResponse:
        self.queries.append(query)
        # Distinct per query, so a run that keeps searching really is
        # finding something new and is not cut short as stagnant.
        return WebSearchResponse(
            query=query,
            answer="a synthesised answer",
            results=[
                WebSearchResult(
                    title=f"Web Hit about {query}",
                    url=f"https://x/{abs(hash(query)) % 1000}",
                    content=f"web text about {query}",
                    score=0.8,
                )
            ],
        )


class _BrokenLLM(MockLLMClient):
    """A model that fails the way a real provider outage fails."""

    def complete_with_tools(self, *a: Any, **k: Any) -> ModelTurn:
        raise RuntimeError("provider unreachable")


class _ConversationCheckingLLM(MockLLMClient):
    """Rejects a conversation that breaks the tool-calling protocol.

    A scripted mock will happily accept any message order, so the bug this
    exists to catch was invisible offline: the loop appended each `tool`
    result *before* the assistant turn whose `tool_calls` it answered, and
    every test still passed. Gemini's OpenAI-compatible endpoint does not
    accept it — it drops the orphaned results and answers 400 "Requests
    ending with a model turn are not supported" — which turned every live
    run into `stop_reason="model_error"` with no confidence anywhere.

    So this double asserts the protocol on every turn, the way a provider
    would, and records the transcript for inspection.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.transcript: list[list[AgentMessage]] = []

    def complete_with_tools(self, messages: Any, **kwargs: Any) -> ModelTurn:
        self.transcript.append(list(messages))
        pending: list[str] = []
        for message in messages:
            if message.role == "assistant":
                if pending:
                    raise AssertionError(
                        "assistant turn arrived before its tool results "
                        f"were answered: {pending}"
                    )
                pending = [call.id for call in (message.tool_calls or [])]
            elif message.role == "tool":
                if not pending:
                    raise AssertionError(
                        f"orphaned tool result {message.tool_call_id!r}: "
                        "no assistant turn requested it"
                    )
                if message.tool_call_id not in pending:
                    raise AssertionError(
                        f"tool result {message.tool_call_id!r} answers no "
                        f"pending call {pending}"
                    )
                pending.remove(message.tool_call_id)
        if pending:
            raise AssertionError(f"unanswered tool calls: {pending}")
        return super().complete_with_tools(messages, **kwargs)


def _gateway(corpus: Any = None, search: Any = None) -> ToolGateway:
    return ToolGateway(
        search=search if search is not None else _StubSearch(),
        corpus=corpus if corpus is not None else _StubCorpus(),
    )


def _call(name: str, query: str = "q", call_id: str = "c") -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments={"query": query})


#: `_forced_verdict` makes one extra model call after a budget stop, and it
#: says which claim it wants settled. Scripting that call by matching the
#: nudge rather than appending keeps it out of the replay cursor the loop
#: is walking.
def _nudge_key(claim: str = "Kampala is the capital of Uganda") -> str:
    return f'settle this claim: "{claim}"'


def _with_nudge(
    script: list[Any], turn: ModelTurn | None = None, *, claim: str | None = None
) -> list[Any]:
    return [*script, (_nudge_key(claim or "Kampala is the capital of Uganda"), turn or ModelTurn(content=ANSWER))]


def _state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "claim": "Kampala is the capital of Uganda",
        "mode": RetrievalMode.GROUNDED,
        FANOUT_CLAIM_ID: "c1",
        FANOUT_CLAIM_TEXT: "Kampala is the capital of Uganda",
    }
    state.update(overrides)
    return state


def _run(
    script: list[Any],
    *,
    budget: AgentBudget | None = None,
    mode: RetrievalMode = RetrievalMode.GROUNDED,
    corpus: Any = None,
    search: Any = None,
    critic: Critic | None = None,
    llm: Any = None,
    allowed_tools: list[str] | None = None,
    **state: Any,
) -> Any:
    """Run `analyze_claim` over `script` and return its single ClaimVerdict."""
    client = llm if llm is not None else MockLLMClient(model="mock", script=script)
    node = build_analyze_claim_node(
        client,
        PROMPTS,
        _gateway(corpus=corpus, search=search),
        budget=budget or AgentBudget(),
        critic=critic,
        allowed_tools=allowed_tools,
    )
    out = node(_state(mode=mode, **state))
    return out["claim_verdicts"][0]


# --- the tool-calling protocol -------------------------------------------


class ToolProtocolTest(unittest.TestCase):
    """The conversation the loop builds, checked the way a provider checks it.

    A mock accepts any message order, so the ordering bug these tests pin
    passed all 326 offline tests and only showed up against live Gemini.
    """

    def _run_checked(self, script: list[Any], **kwargs: Any) -> Any:
        client = _ConversationCheckingLLM(model="mock", script=script)
        # An AssertionError from the double is a real failure, not a fault to
        # swallow, so it must not be absorbed by the loop's fail-open catch.
        node = build_analyze_claim_node(
            client,
            PROMPTS,
            _gateway(corpus=kwargs.pop("corpus", None), search=kwargs.pop("search", None)),
            budget=kwargs.pop("budget", None) or AgentBudget(),
            critic=kwargs.pop("critic", None),
            allowed_tools=kwargs.pop("allowed_tools", None),
        )
        out = node(_state(mode=kwargs.pop("mode", RetrievalMode.GROUNDED), **kwargs))
        return out["claim_verdicts"][0], client.transcript

    def test_a_tool_call_is_answered_after_the_turn_that_asked_for_it(self) -> None:
        claim_verdict, transcript = self._run_checked([
            ModelTurn(tool_calls=[_call("query_web", "age", "call-1")]),
            ModelTurn(content=ANSWER),
        ])
        self.assertEqual(claim_verdict.stop_reason, "final_answer")
        second_turn = transcript[1]
        roles = [message.role for message in second_turn]
        # assistant(tool_calls) must precede the tool result it answers.
        self.assertEqual(roles[-2:], ["assistant", "tool"])
        self.assertEqual(second_turn[-2].tool_calls[0].id, "call-1")
        self.assertEqual(second_turn[-1].tool_call_id, "call-1")

    def test_every_tool_call_gets_exactly_one_result(self) -> None:
        _, transcript = self._run_checked([
            ModelTurn(tool_calls=[
                _call("query_web", "a", "call-1"),
                _call("query_corpus", "b", "call-2"),
            ]),
            ModelTurn(content=ANSWER),
        ])
        final = transcript[-1]
        answered = [
            message.tool_call_id for message in final if message.role == "tool"
        ]
        self.assertEqual(sorted(answered), ["call-1", "call-2"])

    def test_a_refused_tool_is_still_answered(self) -> None:
        # Skipping the reply leaves the call dangling in the assistant turn,
        # which is the same malformed conversation as getting the order wrong.
        _, transcript = self._run_checked([
            ModelTurn(tool_calls=[_call("query_web", "a", "call-1")]),
            ModelTurn(content=ANSWER),
        ], mode=RetrievalMode.CORPUS_ONLY)
        final = transcript[-1]
        refused = [m for m in final if m.role == "tool"]
        self.assertEqual(len(refused), 1)
        self.assertIn("not available", str(refused[0].content))

    def test_a_budget_exhausted_call_is_still_answered(self) -> None:
        _, transcript = self._run_checked([
            ModelTurn(tool_calls=[_call("query_web", "a", "call-1")]),
            ModelTurn(tool_calls=[_call("query_web", "b", "call-2")]),
        ], budget=AgentBudget(max_tool_calls=1, no_progress_patience=5))
        final = transcript[-1]
        answered = {
            message.tool_call_id for message in final if message.role == "tool"
        }
        self.assertIn("call-2", answered)

    def test_the_conversation_never_ends_on_a_model_turn(self) -> None:
        # The literal condition Gemini rejected: a trailing assistant message
        # with its tool calls still pending.
        _, transcript = self._run_checked([
            ModelTurn(tool_calls=[_call("query_web", "a", "call-1")]),
            ModelTurn(content=ANSWER),
        ])
        for turn in transcript:
            self.assertNotEqual(turn[-1].role, "assistant")


# --- text_evidence -------------------------------------------------------


class TextEvidenceNodeTest(unittest.TestCase):
    def _node(self, **kwargs: Any) -> Any:
        return build_text_evidence_node(**kwargs)

    def test_it_normalizes_whitespace(self) -> None:
        out = self._node()({"text": "A\r\n\r\n\r\nB   B  \t"})
        self.assertEqual(out["text"], "A\n\nB B")

    def test_it_keeps_the_raw_text_verbatim(self) -> None:
        raw = "A\r\n\r\n\r\nB   B  \t"
        out = self._node()({"text": raw})
        self.assertEqual(out["text_evidence"].raw_text, raw)

    def test_it_hashes_the_normalized_text(self) -> None:
        first = self._node()({"text": "A   B"})["text_evidence"].content_hash
        second = self._node()({"text": "A B"})["text_evidence"].content_hash
        self.assertEqual(first, second)
        self.assertTrue(first)

    def test_visually_identical_unicode_hashes_the_same(self) -> None:
        # Normalizing before hashing is the point: these are the same text.
        plain = self._node()({"text": "Kampala"})["text_evidence"].content_hash
        fancy = self._node()({"text": "Kampala"})["text_evidence"].content_hash
        self.assertEqual(plain, fancy)

    def test_different_text_hashes_differently(self) -> None:
        first = self._node()({"text": "one"})["text_evidence"].content_hash
        second = self._node()({"text": "two"})["text_evidence"].content_hash
        self.assertNotEqual(first, second)

    def test_it_falls_back_to_the_claim_key(self) -> None:
        out = self._node()({"claim": "from claim"})
        self.assertEqual(out["text"], "from claim")

    def test_it_prefers_text_over_claim(self) -> None:
        out = self._node()({"text": "from text", "claim": "from claim"})
        self.assertEqual(out["text"], "from text")

    def test_overlong_input_is_truncated_and_flagged(self) -> None:
        out = self._node(max_chars=10)({"text": "x" * 100})
        evidence = out["text_evidence"]
        self.assertEqual(len(evidence.text), 10)
        self.assertTrue(evidence.truncated)
        # char_count reports the full size, so the truncation is visible.
        self.assertEqual(evidence.char_count, 100)

    def test_short_input_is_not_flagged(self) -> None:
        self.assertFalse(self._node(max_chars=100)({"text": "short"})["text_evidence"].truncated)

    def test_an_empty_submission_is_a_caller_error(self) -> None:
        # Not a run that quietly reports "unverified": a submission with
        # nothing in it is a bug in the caller.
        with self.assertRaises(ValueError):
            self._node()({"text": "   \n\t "})

    def test_a_non_string_submission_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            self._node()({"text": 42})

    def test_guardrail_allows_appropriate_content(self) -> None:
        guardrail = Mock()
        from src.infrastructure.guardrails import GuardrailResult
        guardrail.check.return_value = GuardrailResult.pass_()

        out = self._node(guardrail=guardrail)({"text": "Uganda has 146 districts."})
        self.assertEqual(out["text"], "Uganda has 146 districts.")
        guardrail.check.assert_called_once_with("Uganda has 146 districts.")

    def test_guardrail_rejects_inappropriate_content(self) -> None:
        guardrail = Mock()
        from src.infrastructure.guardrails import GuardrailResult, RejectionCategory
        guardrail.check.return_value = GuardrailResult.reject(
            category=RejectionCategory.PERSONAL_ADVICE,
            reason="Personal advice requests are not permitted.",
        )

        out = self._node(guardrail=guardrail)({
            "text": "I have a beautiful friend do you think i should marry them"
        })
        self.assertTrue(out.get("guardrail_rejected"))
        self.assertEqual(
            out.get("guardrail_reason"), "Personal advice requests are not permitted."
        )

    def test_combine_verdicts_handles_guardrail_rejection(self) -> None:
        node = build_combine_verdicts_node(MockLLMClient(), PROMPTS)
        state = {
            "guardrail_rejected": True,
            "guardrail_reason": "Personal advice requests are not permitted.",
            "text": "I have a beautiful friend do you think i should marry them",
            "claim_verdicts": [],
            "steps": 1,
        }
        out = node(state)
        self.assertIs(out["verdict"].category, VerdictCategory.UNVERIFIED)
        self.assertIn("Submission rejected", out["verdict"].explanation)
        self.assertIn("Personal advice requests are not permitted", out["verdict"].explanation)
        self.assertEqual(out["investigation"].status.value, "completed")


# --- extract_claims ------------------------------------------------------


class ExtractClaimsNodeTest(unittest.TestCase):
    def _run(self, claims: list[dict[str, Any]], **kwargs: Any) -> Any:
        llm = MockLLMClient(
            model="mock", prompts=PROMPTS, structured={"claim_extractor": {"claims": claims}}
        )
        return build_extract_claims_node(llm, PROMPTS, **kwargs)({"text": "some text"})

    def test_it_produces_one_sub_claim_per_assertion(self) -> None:
        out = self._run([
            {"text": "Kampala is the capital"},
            {"text": "The Nile flows north"},
        ])
        self.assertEqual([c.text for c in out["sub_claims"]],
                         ["Kampala is the capital", "The Nile flows north"])

    def test_ids_are_assigned_in_order_and_are_stable(self) -> None:
        out = self._run([{"text": "a"}, {"text": "b"}, {"text": "c"}])
        self.assertEqual([c.claim_id for c in out["sub_claims"]], ["c1", "c2", "c3"])

    def test_it_keeps_the_source_span_and_hints(self) -> None:
        out = self._run([
            {
                "text": "Kampala is the capital",
                "source_span": "Kampala is the capital, per the gazette.",
                "entities": ["Kampala"],
                "search_hints": ["uganda capital city"],
            }
        ])
        claim = out["sub_claims"][0]
        self.assertEqual(claim.source_span, "Kampala is the capital, per the gazette.")
        self.assertEqual(claim.entities, ["Kampala"])
        self.assertEqual(claim.search_hints, ["uganda capital city"])

    def test_a_missing_source_span_is_none_not_empty_string(self) -> None:
        out = self._run([{"text": "x"}])
        self.assertIsNone(out["sub_claims"][0].source_span)

    def test_near_duplicates_are_collapsed(self) -> None:
        # A model asked to "split a text" reliably restates the same
        # assertion; two verdicts on identical text would double-count.
        out = self._run([
            {"text": "Kampala is the capital"},
            {"text": "Kampala is the capital."},
            {"text": "kampala is the CAPITAL"},
        ])
        self.assertEqual(len(out["sub_claims"]), 1)

    def test_blank_claims_are_dropped(self) -> None:
        out = self._run([{"text": "  "}, {"text": "real"}, {"text": ""}])
        self.assertEqual([c.text for c in out["sub_claims"]], ["real"])

    def test_the_total_is_capped(self) -> None:
        out = self._run([{"text": f"claim {i}"} for i in range(20)], max_claims=3)
        self.assertEqual(len(out["sub_claims"]), 3)

    def test_a_text_with_nothing_checkable_yields_nothing(self) -> None:
        self.assertEqual(self._run([])["sub_claims"], [])

    def test_a_model_failure_yields_no_claims_rather_than_raising(self) -> None:
        class _Broken:
            model = "broken"

            def complete_structured(self, *a: Any, **k: Any) -> Any:
                raise RuntimeError("provider down")

            def complete_text(self, *a: Any, **k: Any) -> str:
                raise RuntimeError("provider down")

        node = build_analyze_claim_node  # keep the import used
        self.assertTrue(node)
        out = build_extract_claims_node(_Broken(), PROMPTS)({"text": "text"})
        self.assertEqual(out["sub_claims"], [])

    def test_it_uses_the_normalized_text(self) -> None:
        seen: list[str] = []

        class _Capturing:
            model = "capturing"

            def complete_structured(self, messages: Any, model_: Any, **k: Any) -> Any:
                seen.append(messages[-1]["content"])
                return model_(claims=[])

        state = {"text_evidence": type("T", (), {"text": "the normalized text"})()}
        build_extract_claims_node(_Capturing(), PROMPTS)(state)
        self.assertEqual(seen, ["the normalized text"])


# --- analyze_claim: the loop --------------------------------------------


class AgentLoopTest(unittest.TestCase):
    def test_a_plain_answer_without_evidence_remains_unverified(self) -> None:
        claim_verdict = _run([ModelTurn(content=ANSWER)])
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.UNVERIFIED)
        self.assertIsNone(claim_verdict.verdict.confidence)
        self.assertIn("No relevant evidence", claim_verdict.assessment)

    def test_the_agent_works_on_the_fanned_out_claim_not_the_document(self) -> None:
        # The `Send` payload, not the run-level `claim`, is the unit of work.
        claim_verdict = _run(
            [ModelTurn(content=ANSWER)],
            claim="the whole submitted text",
            **{FANOUT_CLAIM_TEXT: "the one sub-claim", FANOUT_CLAIM_ID: "c7"},
        )
        self.assertEqual(claim_verdict.sub_claim.text, "the one sub-claim")
        self.assertEqual(claim_verdict.sub_claim.claim_id, "c7")

    def test_the_source_span_reaches_the_verdict(self) -> None:
        claim_verdict = _run(
            [ModelTurn(content=ANSWER)],
            **{FANOUT_CLAIM_SPAN: "Kampala is the capital, per the gazette."},
        )
        self.assertEqual(
            claim_verdict.sub_claim.source_span,
            "Kampala is the capital, per the gazette.",
        )

    def test_tool_results_are_recorded_as_evidence(self) -> None:
        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus", "kampala")]),
            ModelTurn(content=ANSWER),
        ])
        self.assertEqual(len(claim_verdict.evidence), 1)
        self.assertEqual(claim_verdict.evidence[0].source, "corpus/a.md")

    def test_web_hits_are_attributed_to_the_search_not_the_corpus(self) -> None:
        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_web", "kampala")]),
            ModelTurn(content=ANSWER),
        ])
        self.assertEqual(claim_verdict.evidence[0].source, "web_search")
        self.assertTrue(claim_verdict.evidence[0].url.startswith("https://x/"))

    def test_each_claim_keeps_only_its_own_evidence(self) -> None:
        # Nothing is pooled: the payload for one claim's tool result is
        # never visible to another claim's verdict.
        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus", "unique-query", "x")]),
            ModelTurn(content=ANSWER),
        ])
        self.assertEqual(
            [item.text for item in claim_verdict.evidence],
            ["evidence 0 about unique-query"],
        )

    def test_repeated_identical_hits_are_deduplicated(self) -> None:
        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus", "same")]),
            ModelTurn(tool_calls=[_call("query_corpus", "same")]),
            ModelTurn(content=ANSWER),
        ])
        self.assertEqual(len(claim_verdict.evidence), 1)

    def test_citations_are_built_from_the_evidence(self) -> None:
        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_web", "x")]),
            ModelTurn(content=ANSWER),
        ])
        self.assertEqual(len(claim_verdict.verdict.citations), 1)
        self.assertTrue(claim_verdict.verdict.citations[0].url.startswith("https://x/"))

    def test_a_fenced_json_answer_is_still_read(self) -> None:
        claim_verdict = _run([ModelTurn(tool_calls=[_call("query_corpus")]),
                             ModelTurn(content=f"```json\n{ANSWER}\n```")])
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.SUPPORTED)

    def test_an_unknown_category_degrades_to_unverified(self) -> None:
        claim_verdict = _run([
            ModelTurn(content='{"category": "banana", "assessment": "hmm"}')
        ])
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.UNVERIFIED)

    def test_an_out_of_range_confidence_is_clamped(self) -> None:
        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus")]),
            ModelTurn(content='{"category": "supported", "confidence": 4.2}')
        ])
        self.assertEqual(claim_verdict.verdict.confidence, 1.0)

    def test_a_missing_confidence_stays_missing(self) -> None:
        claim_verdict = _run([
            ModelTurn(content='{"category": "unverified", "confidence": null}')
        ])
        self.assertIsNone(claim_verdict.verdict.confidence)

    def test_an_unparseable_answer_degrades_over_the_evidence(self) -> None:
        # A model hiccup must not throw away a completed search.
        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus", "kampala")]),
            ModelTurn(content="I think it's probably fine."),
        ])
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.UNVERIFIED)
        self.assertEqual(len(claim_verdict.evidence), 1)
        self.assertTrue(claim_verdict.assessment)

    def test_an_empty_answer_degrades_to_unverified(self) -> None:
        self.assertIs(
            _run([ModelTurn(content="")]).verdict.category, VerdictCategory.UNVERIFIED
        )


# --- analyze_claim: the stop conditions ---------------------------------


class StopConditionTest(unittest.TestCase):
    def test_no_tool_calls_ends_the_loop(self) -> None:
        claim_verdict = _run([ModelTurn(content=ANSWER)])
        self.assertEqual(claim_verdict.stop_reason, "final_answer")
        self.assertEqual(claim_verdict.iterations, 1)

    def test_the_iteration_budget_ends_the_loop(self) -> None:
        # Each turn returns a *new* hit, so nothing else can stop this.
        corpus = _StubCorpus(hits_per_query=1)
        script = [
            ModelTurn(tool_calls=[_call("query_corpus", f"q{i}", f"c{i}")])
            for i in range(10)
        ]
        claim_verdict = _run(
            script, budget=AgentBudget(max_iterations=3), corpus=corpus
        )
        self.assertEqual(claim_verdict.stop_reason, "iteration_budget")
        self.assertEqual(claim_verdict.iterations, 3)

    def test_the_total_tool_call_budget_ends_the_loop(self) -> None:
        script = [
            ModelTurn(tool_calls=[_call("query_corpus", f"q{i}", f"c{i}")])
            for i in range(10)
        ]
        claim_verdict = _run(
            script,
            budget=AgentBudget(max_iterations=10, max_tool_calls=2, max_corpus_queries=10),
        )
        self.assertEqual(claim_verdict.stop_reason, "tool_call_budget")

    def test_the_corpus_budget_ends_the_loop(self) -> None:
        script = [
            ModelTurn(tool_calls=[_call("query_corpus", f"q{i}", f"c{i}")])
            for i in range(10)
        ]
        claim_verdict = _run(
            script,
            budget=AgentBudget(max_iterations=10, max_tool_calls=10, max_corpus_queries=2),
        )
        self.assertEqual(claim_verdict.stop_reason, "tool_budget_exhausted")

    def test_the_web_budget_ends_the_loop(self) -> None:
        script = [
            ModelTurn(tool_calls=[_call("query_web", f"q{i}", f"c{i}")])
            for i in range(10)
        ]
        claim_verdict = _run(
            script,
            budget=AgentBudget(max_iterations=10, max_tool_calls=10, max_web_queries=2),
        )
        self.assertEqual(claim_verdict.stop_reason, "tool_budget_exhausted")

    def test_a_per_tool_budget_names_the_tool_in_the_trace(self) -> None:
        script = [
            ModelTurn(tool_calls=[_call("query_corpus", f"q{i}", f"c{i}")])
            for i in range(4)
        ]
        claim_verdict = _run(
            script,
            budget=AgentBudget(max_iterations=10, max_tool_calls=10, max_corpus_queries=1),
        )
        refused = [c for c in claim_verdict.tool_calls if not c["ok"]]
        self.assertTrue(refused)
        self.assertIn("corpus budget exhausted", refused[0]["error"])

    def test_no_progress_ends_the_loop(self) -> None:
        # Same query every turn: the corpus keeps returning the same hit, so
        # nothing new is learned even though every call succeeds.
        corpus = _StubCorpus()
        script = [
            ModelTurn(tool_calls=[_call("query_corpus", "identical", f"c{i}")])
            for i in range(6)
        ]
        claim_verdict = _run(
            script,
            budget=AgentBudget(
                max_iterations=10, max_tool_calls=10, max_corpus_queries=10,
                no_progress_patience=1,
            ),
            corpus=corpus,
        )
        self.assertEqual(claim_verdict.stop_reason, "no_progress")
        self.assertEqual(len(corpus.queries), 2)

    def test_patience_above_one_tolerates_a_barren_turn(self) -> None:
        corpus = _StubCorpus()
        script = [
            ModelTurn(tool_calls=[_call("query_corpus", "same", "c0")]),
            ModelTurn(tool_calls=[_call("query_corpus", "different", "c1")]),
            ModelTurn(content=ANSWER),
        ]
        claim_verdict = _run(
            script,
            budget=AgentBudget(no_progress_patience=2, max_corpus_queries=10),
            corpus=corpus,
        )
        self.assertEqual(claim_verdict.stop_reason, "final_answer")
        self.assertEqual(len(claim_verdict.evidence), 2)

    def test_a_model_outage_ends_the_loop_without_raising(self) -> None:
        claim_verdict = _run([], llm=_BrokenLLM())
        self.assertEqual(claim_verdict.stop_reason, "model_error")
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.UNVERIFIED)

    def test_a_model_that_never_stops_is_stopped_by_the_budget(self) -> None:
        # The failure this exists to prevent: a model that asks for another
        # search forever. `no_progress` is disabled so only the hard
        # counters can end it.
        corpus = _StubCorpus(hits_per_query=1)
        script = [
            ModelTurn(tool_calls=[_call("query_corpus", f"unique{i}", f"c{i}")])
            for i in range(50)
        ]
        claim_verdict = _run(
            script,
            budget=AgentBudget(
                max_iterations=4, max_tool_calls=10, max_corpus_queries=10,
                no_progress_patience=99,
            ),
            corpus=corpus,
        )
        self.assertEqual(claim_verdict.stop_reason, "iteration_budget")
        self.assertEqual(claim_verdict.iterations, 4)

    def test_a_model_that_gives_up_at_once_is_still_a_verdict(self) -> None:
        claim_verdict = _run([ModelTurn(content="")])
        self.assertEqual(claim_verdict.stop_reason, "final_answer")
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.UNVERIFIED)

    def test_a_budget_stop_still_asks_for_an_assessment(self) -> None:
        # Running out of budget must yield a shallow verdict, not none.
        corpus = _StubCorpus(hits_per_query=1)
        script = [
            ModelTurn(tool_calls=[_call("query_corpus", f"unique{i}", f"c{i}")])
            for i in range(10)
        ]
        claim_verdict = _run(
            _with_nudge(script),
            budget=AgentBudget(max_iterations=2, max_corpus_queries=10),
            corpus=corpus,
        )
        self.assertEqual(claim_verdict.stop_reason, "iteration_budget")
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.SUPPORTED)
        self.assertIn("sources agree", claim_verdict.assessment)
        # The evidence gathered before the budget ran out is still reported.
        self.assertEqual(len(claim_verdict.evidence), 2)


# --- analyze_claim: tool access -----------------------------------------


class ToolAccessTest(unittest.TestCase):
    def test_a_mode_denied_tool_is_refused_in_the_transcript(self) -> None:
        corpus, search = _StubCorpus(), _StubSearch()
        claim_verdict = _run(
            [
                ModelTurn(tool_calls=[_call("query_web", "kampala")]),
                ModelTurn(content=ANSWER),
            ],
            mode=RetrievalMode.CORPUS_ONLY,
            corpus=corpus,
            search=search,
        )
        self.assertEqual(search.queries, [])
        refused = [c for c in claim_verdict.tool_calls if c["name"] == "query_web"]
        self.assertFalse(refused[0]["ok"])
        self.assertIn("not available", refused[0]["error"])

    def test_the_refusal_names_the_mode(self) -> None:
        claim_verdict = _run(
            [
                ModelTurn(tool_calls=[_call("query_web")]),
                ModelTurn(content=ANSWER),
            ],
            mode=RetrievalMode.CORPUS_ONLY,
        )
        refused = [c for c in claim_verdict.tool_calls if not c["ok"]]
        self.assertIn(RetrievalMode.CORPUS_ONLY.value, refused[0]["error"])

    def test_the_model_is_never_offered_a_denied_tool(self) -> None:
        offered: list[list[str]] = []

        class _Recording(MockLLMClient):
            def complete_with_tools(self, messages: Any, *, tools: Any, **k: Any) -> ModelTurn:
                offered.append([spec.name for spec in tools])
                return ModelTurn(content=ANSWER)

        _run([], mode=RetrievalMode.CORPUS_ONLY, llm=_Recording())
        self.assertEqual(offered[0], ["query_corpus", "critic"])

    def test_an_unknown_tool_is_refused_not_raised(self) -> None:
        claim_verdict = _run([
            ModelTurn(tool_calls=[ToolCall(id="x", name="send_email", arguments={})]),
            ModelTurn(content=ANSWER),
        ])
        refused = [c for c in claim_verdict.tool_calls if not c["ok"]]
        self.assertIn("send_email", refused[0]["name"])

    def test_a_tool_the_allow_list_drops_is_refused(self) -> None:
        claim_verdict = _run(
            [
                ModelTurn(tool_calls=[_call("query_corpus", "x")]),
                ModelTurn(content=ANSWER),
            ],
            allowed_tools=["query_web"],
        )
        refused = [c for c in claim_verdict.tool_calls if not c["ok"]]
        self.assertIn("not available", refused[0]["error"])

    def test_an_empty_allow_list_still_produces_a_verdict(self) -> None:
        claim_verdict = _run([ModelTurn(content=ANSWER)], allowed_tools=[])
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.UNVERIFIED)
        self.assertIsNone(claim_verdict.verdict.confidence)

    def test_a_failing_tool_does_not_end_the_run(self) -> None:
        class _Exploding:
            def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
                raise RuntimeError("embedding store unreachable")

        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus", "x")]),
            ModelTurn(content=ANSWER),
        ], corpus=_Exploding())
        self.assertEqual(claim_verdict.evidence, [])
        failed = [c for c in claim_verdict.tool_calls if not c["ok"]]
        self.assertIn("unreachable", failed[0]["error"])
        self.assertIs(claim_verdict.verdict.category, VerdictCategory.UNVERIFIED)

    def test_a_failed_search_is_not_logged_as_a_successful_empty_one(self) -> None:
        # A timeout and a search that found nothing look identical unless
        # the trace says which happened, and an operator debugging an
        # unverified claim needs that distinction.
        class _Exploding:
            def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
                raise RuntimeError("timeout")

        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus", "x")]),
            ModelTurn(content=ANSWER),
        ], corpus=_Exploding())
        self.assertEqual(claim_verdict.tool_calls[0]["ok"], False)
        self.assertNotIn("hits", claim_verdict.tool_calls[0])

    def test_a_real_empty_search_is_logged_as_a_success(self) -> None:
        class _Empty:
            def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
                return []

        claim_verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus", "x")]),
            ModelTurn(content=ANSWER),
        ], corpus=_Empty())
        self.assertEqual(claim_verdict.tool_calls[0]["ok"], True)
        self.assertEqual(claim_verdict.tool_calls[0]["hits"], 0)

    def test_a_denied_tool_does_not_spend_the_search_budget(self) -> None:
        # It never reached a provider, so it must not count against the
        # run's calls — and must not look like a barren search either.
        search = _StubSearch()
        script = [
            ModelTurn(tool_calls=[_call("query_web", f"q{i}", f"w{i}")])
            for i in range(3)
        ] + [ModelTurn(content=ANSWER)]
        claim_verdict = _run(
            script,
            mode=RetrievalMode.CORPUS_ONLY,
            search=search,
            budget=AgentBudget(max_tool_calls=1, max_web_queries=1),
        )
        self.assertEqual(search.queries, [])
        self.assertEqual(claim_verdict.stop_reason, "final_answer")
        self.assertEqual(len(claim_verdict.tool_calls), 3)
        self.assertTrue(all(not c["ok"] for c in claim_verdict.tool_calls))

    def test_a_tool_result_is_fed_back_to_the_model(self) -> None:
        seen: list[list[AgentMessage]] = []

        class _Watching(MockLLMClient):
            def complete_with_tools(self, messages: Any, *, tools: Any, **k: Any) -> ModelTurn:
                seen.append(list(messages))
                if len(seen) == 1:
                    return ModelTurn(tool_calls=[_call("query_corpus", "x")])
                return ModelTurn(content=ANSWER)

        _run([], llm=_Watching())
        roles = [message.role for message in seen[1]]
        self.assertIn("tool", roles)
        self.assertIn("assistant", roles)

    def test_the_critic_can_be_called_and_shapes_nothing(self) -> None:
        class _CriticLLM:
            model = "critic-hybrid"

            def complete_with_tools(self, messages: Any, *, tools: Any, **k: Any) -> ModelTurn:
                if any(message.role == "tool" for message in messages):
                    return ModelTurn(content=ANSWER)
                return ModelTurn(tool_calls=[
                    ToolCall(id="k", name="critic", arguments={"reasoning": "thin", "claim": "x"})
                ])

            def complete_structured(self, messages: Any, model_: Any, **k: Any) -> Any:
                return model_(sufficient=False, gaps=["no date"], next_query_hint="dob")

        critic = Critic(_CriticLLM(), PROMPTS)
        claim_verdict = _run([], llm=_CriticLLM(), critic=critic)
        self.assertEqual(claim_verdict.stop_reason, "final_answer")
        self.assertEqual([c["name"] for c in claim_verdict.tool_calls], ["critic"])

    def test_asking_the_critic_twice_does_not_count_as_barren_searching(self) -> None:
        # The critic returns no evidence by design. Counting it as a fruitless
        # search would let one consultation end the run, denying the model
        # the second opinion it asked for.
        class _TwiceThenAnswer:
            model = "critic-twice"

            def __init__(self) -> None:
                self.turns = 0

            def complete_with_tools(self, messages: Any, *, tools: Any, **k: Any) -> ModelTurn:
                self.turns += 1
                if self.turns <= 2:
                    return ModelTurn(tool_calls=[
                        ToolCall(id=f"k{self.turns}", name="critic",
                                 arguments={"reasoning": "still thin", "claim": "x"})
                    ])
                return ModelTurn(content=ANSWER)

            def complete_structured(self, messages: Any, model_: Any, **k: Any) -> Any:
                return model_(sufficient=False, gaps=["no date"], next_query_hint="dob")

        claim_verdict = _run(
            [], llm=_TwiceThenAnswer(), critic=Critic(_TwiceThenAnswer(), PROMPTS)
        )
        self.assertEqual(claim_verdict.stop_reason, "final_answer")
        self.assertEqual([c["name"] for c in claim_verdict.tool_calls], ["critic", "critic"])

    def test_the_critic_can_be_switched_off(self) -> None:
        offered: list[list[str]] = []

        class _Recording(MockLLMClient):
            def complete_with_tools(self, messages: Any, *, tools: Any, **k: Any) -> ModelTurn:
                offered.append([spec.name for spec in tools])
                return ModelTurn(content=ANSWER)

        _run([], budget=AgentBudget(critic_enabled=False), llm=_Recording())
        self.assertNotIn("critic", offered[0])

    def test_several_calls_in_one_turn_all_run(self) -> None:
        corpus = _StubCorpus()
        search = _StubSearch()
        claim_verdict = _run(
            [
                ModelTurn(tool_calls=[
                    _call("query_corpus", "kampala", "a"),
                    _call("query_web", "kampala", "b"),
                ]),
                ModelTurn(content=ANSWER),
            ],
            corpus=corpus,
            search=search,
        )
        self.assertEqual(len(claim_verdict.evidence), 2)
        self.assertEqual(len(claim_verdict.tool_calls), 2)

    def test_a_failing_call_does_not_stop_its_siblings(self) -> None:
        claim_verdict = _run([
            ModelTurn(tool_calls=[
                _call("query_web", "denied", "a"),
                _call("query_corpus", "allowed", "b"),
            ]),
            ModelTurn(content=ANSWER),
        ], mode=RetrievalMode.CORPUS_ONLY)
        self.assertEqual([c["ok"] for c in claim_verdict.tool_calls], [False, True])


# --- combine_verdicts ----------------------------------------------------


class ToolAllowListRegressionTest(unittest.TestCase):
    """Exercise offered tools and real dispatch together with offline providers."""

    def _exercise(
        self,
        allowed: list[str] | None,
        expected: list[str],
        *,
        mode: RetrievalMode = RetrievalMode.GROUNDED,
        budget: AgentBudget | None = None,
        repeat_requests: bool = False,
    ) -> Any:
        corpus, search = _StubCorpus(), _StubSearch()
        critic = Mock(spec=Critic)
        critic.review.return_value = CriticReport(sufficient=False, gaps=["Unit fixture"])
        offered: list[list[str]] = []

        class _Recording(_ConversationCheckingLLM):
            def complete_with_tools(self, messages: Any, *, tools: Any, **kwargs: Any) -> ModelTurn:
                offered.append([spec.name for spec in tools])
                return super().complete_with_tools(messages, tools=tools, **kwargs)

        names = ["query_corpus", "query_web", "critic", "unknown_tool"]
        requested = ModelTurn(tool_calls=[_call(name, call_id=name) for name in names])
        answer = ModelTurn(content=(
            '{"category":"unverified","confidence":0,"assessment":"Unit authorization fixture."}'
        ))
        script = [requested, requested, answer] if repeat_requests else [requested, answer]
        client = _Recording(model="mock", script=script)
        original = None if allowed is None else list(allowed)
        verdict = _run(
            [], llm=client, allowed_tools=allowed, mode=mode,
            budget=budget or AgentBudget(), corpus=corpus, search=search, critic=critic,
        )

        self.assertEqual(allowed, original, "The caller's allow-list must not be mutated")
        self.assertEqual(offered, [expected] * len(script))
        self.assertEqual(len(corpus.queries), int("query_corpus" in expected))
        self.assertEqual(len(search.queries), int("query_web" in expected))
        self.assertEqual(critic.review.call_count, int("critic" in expected))
        self.assertEqual(verdict.iterations, 2)
        for name in names:
            entries = [call for call in verdict.tool_calls if call["name"] == name]
            self.assertTrue(entries, name)
            self.assertTrue(all(call["ok"] == (name in expected) for call in entries), name)
            if name not in expected:
                self.assertTrue(all("not available" in call["error"] for call in entries), name)
        return verdict

    def test_none_preserves_the_default_catalogue_and_execution(self) -> None:
        verdict = self._exercise(None, ["query_corpus", "query_web", "critic"])
        self.assertEqual(verdict.stop_reason, "final_answer")

    def test_empty_list_offers_nothing_and_denies_all_providers_in_every_mode(self) -> None:
        for mode in RetrievalMode:
            with self.subTest(mode=mode):
                verdict = self._exercise([], [], mode=mode)
                self.assertEqual(verdict.stop_reason, "final_answer")
                self.assertEqual(verdict.evidence, [])

    def test_restricted_subsets_authorize_only_the_named_tools(self) -> None:
        for allowed, expected in (
            (["query_corpus"], ["query_corpus"]),
            (["query_web"], ["query_web"]),
            (["critic"], ["critic"]),
            (["critic", "query_corpus"], ["query_corpus", "critic"]),
        ):
            with self.subTest(allowed=allowed):
                self._exercise(allowed, expected)

    def test_unknown_names_in_the_allow_list_do_not_authorize_unknown_tools(self) -> None:
        for allowed, expected in (
            (["unknown_tool"], []),
            (["unknown_tool", "query_web"], ["query_web"]),
        ):
            with self.subTest(allowed=allowed):
                self._exercise(allowed, expected)

    def test_allow_lists_cannot_expand_retrieval_mode_permissions(self) -> None:
        for mode, allowed, expected in (
            (RetrievalMode.CORPUS_ONLY, None, ["query_corpus", "critic"]),
            (RetrievalMode.UNGROUNDED, None, ["query_web", "critic"]),
            (RetrievalMode.CORPUS_ONLY, ["query_web"], []),
            (RetrievalMode.UNGROUNDED, ["query_corpus"], []),
            (RetrievalMode.CORPUS_ONLY, ["query_web", "query_corpus"], ["query_corpus"]),
            (RetrievalMode.UNGROUNDED, ["query_web", "query_corpus"], ["query_web"]),
        ):
            with self.subTest(mode=mode, allowed=allowed):
                self._exercise(allowed, expected, mode=mode)

    def test_disabled_critic_remains_denied_even_when_allow_list_names_it(self) -> None:
        budget = AgentBudget(critic_enabled=False)
        self._exercise(["critic"], [], budget=budget)
        self._exercise(None, ["query_corpus", "query_web"], budget=budget)

    def test_repeated_denied_requests_remain_bounded_by_the_iteration_limit(self) -> None:
        verdict = self._exercise(
            [], [], repeat_requests=True,
            budget=AgentBudget(max_iterations=2, max_tool_calls=1),
        )
        self.assertEqual(verdict.stop_reason, "iteration_budget")
        self.assertEqual(len(verdict.tool_calls), 8)
        self.assertEqual(verdict.evidence, [])


class _VerdictLLM:
    model = "combiner"

    def __init__(self, summary: str = "The text is partly accurate.") -> None:
        self._summary = summary

    def complete_structured(self, messages: Any, model_: Any, **k: Any) -> Any:
        return model_(summary=self._summary)


def _verdict(
    claim_id: str,
    text: str,
    category: VerdictCategory,
    *,
    confidence: float | None = 0.8,
    assessment: str = "The evidence bears on the claim.",
    evidence_source: str | None = None,
) -> Any:
    from src.domain.models import ClaimVerdict, EvidenceDocument, SourceReference, Verdict

    evidence = (
        [EvidenceDocument(title="T", source=evidence_source, text="t", score=0.9)]
        if evidence_source
        else []
    )
    return ClaimVerdict(
        sub_claim=SubClaim(claim_id=claim_id, text=text),
        verdict=Verdict(
            category=category,
            confidence=confidence,
            explanation="",
            citations=[
                SourceReference(title="T", url="https://x/1", provenance=evidence_source or "p")
            ],
        ),
        assessment=assessment,
        evidence=evidence,
    )


class CombineVerdictsNodeTest(unittest.TestCase):
    def _run(self, claim_verdicts: list[Any], llm: Any = None) -> dict[str, Any]:
        node = build_combine_verdicts_node(llm or _VerdictLLM(), PROMPTS)
        return node({"claim_verdicts": claim_verdicts, "steps": 3})

    def test_it_attaches_the_per_claim_explanations(self) -> None:
        out = self._run([
            _verdict("c1", "Kampala is the capital", VerdictCategory.SUPPORTED)
        ])
        attached = out["investigation"].claim_verdicts[0]
        self.assertTrue(attached.verdict.explanation.startswith('The text claims: "'))
        self.assertIn("SUPPORTED", attached.verdict.explanation)

    def test_the_document_verdict_aggregates_the_categories(self) -> None:
        out = self._run([
            _verdict("c1", "a", VerdictCategory.SUPPORTED),
            _verdict("c2", "b", VerdictCategory.REFUTED),
        ])
        self.assertIs(out["verdict"].category, VerdictCategory.MIXED)

    def test_the_summary_leads_with_the_model_sentence(self) -> None:
        out = self._run([_verdict("c1", "a", VerdictCategory.SUPPORTED, evidence_source="corpus/unit.md")])
        self.assertTrue(out["verdict"].explanation.startswith("The text is partly accurate."))

    def test_the_summary_lists_every_claim(self) -> None:
        out = self._run([
            _verdict("c1", "Kampala is the capital", VerdictCategory.SUPPORTED),
            _verdict("c2", "The Nile flows north", VerdictCategory.UNVERIFIED, confidence=None),
        ])
        summary = out["verdict"].explanation
        self.assertIn("2 testable claims", summary)
        self.assertIn('"Kampala is the capital"', summary)
        self.assertIn('"The Nile flows north"', summary)

    def test_a_failed_summary_still_reports_the_breakdown(self) -> None:
        class _Broken:
            model = "broken"

            def complete_structured(self, *a: Any, **k: Any) -> Any:
                raise RuntimeError("provider down")

        out = self._run([_verdict("c1", "a", VerdictCategory.SUPPORTED)], llm=_Broken())
        self.assertIn("1 testable claim", out["verdict"].explanation)
        self.assertIs(out["verdict"].category, VerdictCategory.SUPPORTED)

    def test_evidence_is_unioned_but_each_claim_keeps_its_own(self) -> None:
        out = self._run([
            _verdict("c1", "a", VerdictCategory.SUPPORTED, evidence_source="corpus/a.md"),
            _verdict("c2", "b", VerdictCategory.SUPPORTED, evidence_source="web_search"),
        ])
        self.assertEqual(len(out["evidence"]), 2)
        per_claim = out["investigation"].claim_verdicts
        self.assertEqual(per_claim[0].evidence[0].source, "corpus/a.md")
        self.assertEqual(per_claim[1].evidence[0].source, "web_search")

    def test_citations_are_deduplicated_across_claims(self) -> None:
        out = self._run([
            _verdict("c1", "a", VerdictCategory.SUPPORTED),
            _verdict("c2", "b", VerdictCategory.SUPPORTED),
        ])
        self.assertEqual(len(out["verdict"].citations), 1)

    def test_no_claims_is_unverified_and_says_so(self) -> None:
        out = self._run([])
        self.assertIs(out["verdict"].category, VerdictCategory.UNVERIFIED)
        self.assertIn("No testable claims", out["verdict"].explanation)
        self.assertIsNotNone(out["investigation"])

    def test_the_step_count_includes_this_node(self) -> None:
        out = self._run([_verdict("c1", "a", VerdictCategory.SUPPORTED)])
        self.assertEqual(out["investigation"].steps_taken, 4)

    def test_the_verdict_node_returns_an_empty_delta_without_clearing(self) -> None:
        # Existing reduced results remain; formatted aggregate copies must
        # not be appended again and double-counted.
        out = self._run([_verdict("c1", "a", VerdictCategory.SUPPORTED)])
        self.assertEqual(out["claim_verdicts"], [])

    def test_the_investigation_records_the_sub_claims(self) -> None:
        out = self._run([
            _verdict("c1", "a", VerdictCategory.SUPPORTED),
            _verdict("c2", "b", VerdictCategory.REFUTED),
        ])
        self.assertEqual(
            [c.claim_id for c in out["investigation"].sub_claims], ["c1", "c2"]
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
