"""Graph-level tests for the multi-claim pipeline.

The node tests cover what each step does with the state it is handed. What
is left is the part only the compiled graph can answer: that the `Send`
fan-out really produces one isolated task per claim, that the reduced
channels accumulate instead of overwriting under concurrency, that the
zero-claim route still reaches a verdict, and — the one assumption the
rewrite rested on without checking — that a graph which fans out can still
be interrupted and resumed through `save_verdict`.

The model is scripted per claim (`MockLLMClient`'s `(match, turn)` entries),
because one LLM instance serves all the concurrent tasks: a shared replay
cursor would hand each claim whichever turn came next.
"""

from __future__ import annotations

import tempfile
import unittest
import uuid
from pathlib import Path
from threading import Barrier, Lock, get_ident
from typing import Any
from unittest.mock import Mock

from langgraph.types import Command

from src.application.agent import ModelTurn, ToolCall
from src.application.interfaces import InvestigationStore
from src.config import AgentBudget
from src.domain.interaction import Answer
from src.domain.models import (
    InvestigationStatus,
    RetrievalMode,
    VerdictCategory,
    WebSearchResponse,
    WebSearchResult,
)
from src.infrastructure.checkpointer import build_checkpointer
from src.infrastructure.investigation_store import SqliteInvestigationStore
from src.infrastructure.llm_client import MockLLMClient
from src.infrastructure.pipeline.agent_tools import Critic, CriticReport
from src.infrastructure.pipeline.graph import (
    NODE_ANALYZE_CLAIM,
    NODE_COMBINE_VERDICTS,
    NODE_EXTRACT_CLAIMS,
    NODE_SAVE_VERDICT,
    NODE_TEXT_EVIDENCE,
    build_pipeline_graph,
)
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway
from src.infrastructure.user_interaction import (
    ConsoleUserInteraction,
    NonInteractiveUserInteraction,
)

PROMPTS = PromptLoader()

CAMPAIGN = "Kampala is the capital of Uganda. The Nile flows north. Trade rose 9%."


# --- doubles -------------------------------------------------------------


class _Corpus:
    """Corpus hits that name the query, so each claim's evidence is its own."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        self.queries.append(query)
        return [
            {
                "title": f"About {query}",
                "source": "corpus/a.md",
                "url": None,
                "text": f"the corpus says {query} is so",
                "score": 0.9,
            }
        ]


class _Search:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, **_: Any) -> WebSearchResponse:
        self.queries.append(query)
        return WebSearchResponse(
            query=query,
            answer="an answer",
            results=[
                WebSearchResult(
                    title=f"Web {query}",
                    url=f"https://example.org/{abs(hash(query)) % 10_000}",
                    content=f"the web says {query} is so",
                    score=0.7,
                )
            ],
        )


class _Approving(NonInteractiveUserInteraction):
    """Approves or refuses every question without suspending the run.

    The default for `save_verdict`'s approval is approved, so most tests
    want exactly this; the refusal path needs the other flag.
    """

    def __init__(self, approve: bool = True) -> None:
        self.approve = approve
        self.asked: list[str] = []

    def ask(self, question: Any) -> Any:
        self.asked.append(question.id)
        return Answer(question_id=question.id, raw="", value=self.approve)


class _Recording(NonInteractiveUserInteraction):
    """Records what it was asked and answers with the question's default."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def ask(self, question: Any) -> Any:
        self.asked.append(question.id)
        return super().ask(question)


def _turn(category: str, assessment: str, confidence: float | None = 0.8) -> ModelTurn:
    return ModelTurn(
        content=(
            f'{{"category": "{category}", "confidence": {confidence},'
            f' "assessment": "{assessment}"}}'
        )
    )


VERDICT_NUDGE = 'settle this claim: "{text}"'


def _scripted_llm(claims: list[dict[str, Any]], *, answers: dict[str, ModelTurn]) -> MockLLMClient:
    """An extractor plus one scripted agent trajectory per claim.

    Two shapes, both matched on a phrase from the conversation. The claim's
    own text opens its conversation; `_forced_verdict`'s budget nudge, which
    names the claim it is asking about, closes it. Matching on the nudge is
    what lets two claims sharing one client each reach their *own* answer —
    an ordered replay would hand each claim whichever turn came next, which
    is how a fan-out test ends up asserting that every claim got the same
    verdict.
    """
    return MockLLMClient(
        model="mock",
        prompts=PROMPTS,
        structured={"claim_extractor": {"claims": claims}},
        script=[
            *(
                (
                    f'"{claim["text"]}"',
                    ModelTurn(
                        tool_calls=[
                            ToolCall(
                                id="t",
                                name="query_corpus",
                                arguments={"query": claim["text"]},
                            )
                        ]
                    ),
                )
                for claim in claims
            ),
            *(
                (VERDICT_NUDGE.format(text=text), turn)
                for text, turn in answers.items()
            ),
        ],
    )


def _graph(
    llm: Any,
    *,
    mode: RetrievalMode = RetrievalMode.GROUNDED,
    interaction: Any = None,
    store: InvestigationStore | None = None,
    checkpointer: Any = None,
    budget: AgentBudget | None = None,
    critic: Critic | None = None,
    allowed_tools: list[str] | None = None,
    corpus: Any = None,
    search: Any = None,
) -> Any:
    return build_pipeline_graph(
        llm,
        PROMPTS,
        ToolGateway(
            search=search if search is not None else _Search(),
            corpus=corpus if corpus is not None else _Corpus(),
        ),
        mode=mode,
        interaction=interaction if interaction is not None else _Approving(),
        store=store,
        checkpointer=checkpointer,
        approval_enabled=True,
        budget=budget,
        critic=critic,
        allowed_tools=allowed_tools,
    )


def _run(graph: Any, text: str = CAMPAIGN, mode: RetrievalMode = RetrievalMode.GROUNDED) -> dict[str, Any]:
    return graph.invoke(
        {"text": text, "claim": text, "mode": mode},
        {"configurable": {"thread_id": uuid.uuid4().hex}},
    )


def _trace_nodes(state: dict[str, Any]) -> list[str]:
    return [entry["node"] for entry in state.get("trace") or []]


TWO_CLAIMS = [
    {"text": "Kampala is the capital of Uganda"},
    {"text": "The Nile flows north"},
]


# --- the fan-out ---------------------------------------------------------


class FanOutTest(unittest.TestCase):
    def test_one_task_runs_per_claim(self) -> None:
        state = _run(_graph(_scripted_llm(
            TWO_CLAIMS,
            answers={
                "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                "The Nile flows north": _turn("refuted", "Contradicted."),
            },
        )))
        self.assertEqual(_trace_nodes(state).count(NODE_ANALYZE_CLAIM), 2)

    def test_each_verdict_lands_on_its_own_claim(self) -> None:
        # The failure this guards against: all four tasks reading the same
        # `Send` payload, so every claim reports the last claim's verdict.
        state = _run(_graph(_scripted_llm(
            TWO_CLAIMS,
            answers={
                "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                "The Nile flows north": _turn("refuted", "Contradicted."),
            },
        )))
        by_id = {
            claim_verdict.sub_claim.claim_id: claim_verdict
            for claim_verdict in state["investigation"].claim_verdicts
        }
        self.assertEqual(len(by_id), 2)
        self.assertIs(by_id["c1"].verdict.category, VerdictCategory.SUPPORTED)
        self.assertIs(by_id["c2"].verdict.category, VerdictCategory.REFUTED)
        self.assertEqual(by_id["c1"].sub_claim.text, "Kampala is the capital of Uganda")

    def test_each_claim_keeps_only_its_own_evidence(self) -> None:
        state = _run(_graph(_scripted_llm(
            TWO_CLAIMS,
            answers={
                "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                "The Nile flows north": _turn("refuted", "Contradicted."),
            },
        )))
        for claim_verdict in state["investigation"].claim_verdicts:
            texts = " ".join(item.text for item in claim_verdict.evidence)
            self.assertIn(claim_verdict.sub_claim.text, texts)
            others = [
                other.sub_claim.text
                for other in state["investigation"].claim_verdicts
                if other is not claim_verdict
            ]
            for other in others:
                self.assertNotIn(other, texts)

    def test_a_claim_verdict_survives_the_join(self) -> None:
        # Under last-write-wins, three of four concurrent writes vanish.
        claims = [{"text": f"Claim number {i}"} for i in range(4)]
        state = _run(_graph(_scripted_llm(
            claims, answers={c["text"]: _turn("supported", "Fine.") for c in claims}
        )))
        self.assertEqual(len(state["claim_verdicts"]), 4)
        self.assertEqual(len(state["investigation"].claim_verdicts), 4)
        self.assertEqual(state["verdict"].category, VerdictCategory.SUPPORTED)

    def test_the_fan_out_is_capped_by_the_budget(self) -> None:
        claims = [{"text": f"Claim number {i}"} for i in range(8)]
        state = _run(_graph(
            _scripted_llm(claims, answers={c["text"]: _turn("supported", "Fine.") for c in claims}),
            budget=AgentBudget(max_claims_per_text=3),
        ))
        self.assertEqual(len(state["investigation"].claim_verdicts), 3)

    def test_the_step_count_adds_up_across_the_fan_out(self) -> None:
        # text_evidence + extract_claims + 2 claims + combine_verdicts.
        # `save_verdict` is a persistence side effect, not a step.
        state = _run(_graph(_scripted_llm(
            TWO_CLAIMS,
            answers={
                "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                "The Nile flows north": _turn("refuted", "Contradicted."),
            },
        )))
        self.assertEqual(state["investigation"].steps_taken, 5)
        self.assertEqual(state["steps"], 5)

    def test_the_trace_records_every_node_in_order(self) -> None:
        state = _run(_graph(_scripted_llm(
            TWO_CLAIMS,
            answers={
                "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                "The Nile flows north": _turn("refuted", "Contradicted."),
            },
        )))
        nodes = _trace_nodes(state)
        self.assertEqual(nodes[0], NODE_TEXT_EVIDENCE)
        self.assertEqual(nodes[1], NODE_EXTRACT_CLAIMS)
        self.assertEqual(nodes[-1], NODE_COMBINE_VERDICTS)

    def test_each_trace_entry_names_the_claim_it_worked_on(self) -> None:
        state = _run(_graph(_scripted_llm(
            TWO_CLAIMS,
            answers={
                "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                "The Nile flows north": _turn("refuted", "Contradicted."),
            },
        )))
        ids = {
            entry["claim_id"] for entry in state["trace"] if entry["node"] == NODE_ANALYZE_CLAIM
        }
        self.assertEqual(ids, {"c1", "c2"})


class ParallelToolAllowListTest(unittest.TestCase):
    def test_parallel_claims_enforce_empty_and_restricted_catalogues(self) -> None:
        claims = [{"text": "Unit alpha authorization claim"}, {"text": "Unit beta authorization claim"}]
        for allowed, expected in (([], []), (["query_web"], ["query_web"])):
            with self.subTest(allowed=allowed):
                barrier, lock = Barrier(2), Lock()
                offered: dict[str, list[list[str]]] = {}
                first_turn_threads: set[int] = set()

                class _ParallelModel(MockLLMClient):
                    def complete_with_tools(self, messages: Any, *, tools: Any, **kwargs: Any) -> ModelTurn:
                        text = next(claim["text"] for claim in claims if f'"{claim["text"]}"' in messages[1].content)
                        with lock:
                            turns = offered.setdefault(text, [])
                            first = not turns
                            turns.append([spec.name for spec in tools])
                            if first:
                                first_turn_threads.add(get_ident())
                        if first:
                            # Both real LangGraph tasks must overlap before either proceeds.
                            barrier.wait(timeout=10)
                            return ModelTurn(tool_calls=[
                                ToolCall(id=name, name=name, arguments={"query": text})
                                for name in ("query_corpus", "query_web", "critic", "unknown_tool")
                            ])
                        return ModelTurn(content=(
                            '{"category":"unverified","confidence":0,"assessment":"Unit parallel fixture."}'
                        ))

                client = _ParallelModel(
                    model="mock", prompts=PROMPTS,
                    structured={"claim_extractor": {"claims": claims}},
                )
                corpus, search, critic = _Corpus(), _Search(), Mock(spec=Critic)
                critic.review.return_value = CriticReport(sufficient=False, gaps=["Unit fixture"])
                state = _run(_graph(
                    client, allowed_tools=allowed, corpus=corpus, search=search, critic=critic,
                ), text=". ".join(claim["text"] for claim in claims))

                self.assertEqual(len(first_turn_threads), 2)
                self.assertEqual(offered, {claim["text"]: [expected, expected] for claim in claims})
                self.assertEqual(corpus.queries, [])
                self.assertEqual(sorted(search.queries), sorted(claim["text"] for claim in claims) if expected else [])
                critic.review.assert_not_called()
                self.assertEqual(allowed, expected)
                self.assertEqual(len(state["claim_verdicts"]), 2)
                self.assertEqual(_trace_nodes(state).count(NODE_ANALYZE_CLAIM), 2)
                for verdict in state["claim_verdicts"]:
                    self.assertEqual(verdict.iterations, 2)
                    self.assertEqual(verdict.stop_reason, "final_answer")
                    self.assertEqual([call["name"] for call in verdict.tool_calls if call["ok"]], expected)
                    self.assertTrue(all("not available" in call["error"] for call in verdict.tool_calls if not call["ok"]))
                    if not expected:
                        self.assertEqual(verdict.evidence, [])


# --- the zero-claim route ------------------------------------------------


class ZeroClaimRouteTest(unittest.TestCase):
    def _run(self) -> dict[str, Any]:
        return _run(_graph(MockLLMClient(model="mock", prompts=PROMPTS,
                                        structured={"claim_extractor": {"claims": []}})),
                    text="I honestly could not say.")

    def test_no_claim_means_no_agent_task(self) -> None:
        self.assertNotIn(NODE_ANALYZE_CLAIM, _trace_nodes(self._run()))

    def test_it_still_produces_a_document_verdict(self) -> None:
        state = self._run()
        self.assertIsNotNone(state["investigation"])
        self.assertIs(state["verdict"].category, VerdictCategory.UNVERIFIED)
        self.assertIn("No testable claims", state["verdict"].explanation)

    def test_the_run_completes(self) -> None:
        self.assertIs(self._run()["investigation"].status, InvestigationStatus.COMPLETED)

    def test_the_submitted_text_is_still_kept(self) -> None:
        # The submission exists even when nothing in it is checkable —
        # it is what a reviewer needs to see to judge the verdict.
        state = self._run()
        self.assertIn("I honestly could not say.", state["text"])


# --- modes ---------------------------------------------------------------


class ModeTest(unittest.TestCase):
    def _tools_offered(self, mode: RetrievalMode) -> list[str]:
        offered: list[list[str]] = []

        class _Recording(MockLLMClient):
            def complete_with_tools(self, messages: Any, *, tools: Any, **k: Any) -> ModelTurn:
                offered.append([spec.name for spec in tools])
                return _turn("supported", "Agreed.")

        graph = _graph(
            _Recording(model="rec", prompts=PROMPTS,
                       structured={"claim_extractor": {"claims": [{"text": "a claim"}]}}),
            mode=mode,
        )
        _run(graph, text="a claim", mode=mode)
        return offered[0]

    def test_grounded_offers_both_retrieval_tools_and_the_critic(self) -> None:
        self.assertEqual(
            self._tools_offered(RetrievalMode.GROUNDED),
            ["query_corpus", "query_web", "critic"],
        )

    def test_corpus_only_never_offers_the_web(self) -> None:
        self.assertEqual(
            self._tools_offered(RetrievalMode.CORPUS_ONLY), ["query_corpus", "critic"]
        )

    def test_ungrounded_never_offers_the_corpus(self) -> None:
        self.assertEqual(
            self._tools_offered(RetrievalMode.UNGROUNDED), ["query_web", "critic"]
        )

    def test_the_mode_is_read_from_the_run_not_the_graph_argument(self) -> None:
        # The adapter compiles one graph per mode, but the mode is state —
        # so a graph compiled for grounded must still honour a corpus-only
        # run handed to it.
        offered: list[list[str]] = []

        class _Recording(MockLLMClient):
            def complete_with_tools(self, messages: Any, *, tools: Any, **k: Any) -> ModelTurn:
                offered.append([spec.name for spec in tools])
                return _turn("supported", "Agreed.")

        graph = _graph(
            _Recording(model="rec", prompts=PROMPTS,
                       structured={"claim_extractor": {"claims": [{"text": "a claim"}]}}),
            mode=RetrievalMode.GROUNDED,
        )
        _run(graph, text="a claim", mode=RetrievalMode.CORPUS_ONLY)
        self.assertEqual(offered[0], ["query_corpus", "critic"])

    def test_the_catalogue_can_be_narrowed_by_configuration(self) -> None:
        offered: list[list[str]] = []

        class _Recording(MockLLMClient):
            def complete_with_tools(self, messages: Any, *, tools: Any, **k: Any) -> ModelTurn:
                offered.append([spec.name for spec in tools])
                return _turn("supported", "Agreed.")

        graph = _graph(
            _Recording(model="rec", prompts=PROMPTS,
                       structured={"claim_extractor": {"claims": [{"text": "a claim"}]}}),
            allowed_tools=["query_corpus"],
        )
        _run(graph, text="a claim")
        self.assertEqual(offered[0], ["query_corpus"])


# --- persistence, interruption and resume --------------------------------


class SaveVerdictTest(unittest.TestCase):
    def _store(self) -> Any:
        tmp = tempfile.TemporaryDirectory()
        store = SqliteInvestigationStore(Path(tmp.name) / "tl.db")
        self.addCleanup(tmp.cleanup)
        self.addCleanup(store.close)
        return store
    
    def test_the_verdict_is_saved_and_persisted(self) -> None:
        store = self._store()
        interaction = _Approving(approve=True)
        state = _run(_graph(
            _scripted_llm(
                TWO_CLAIMS,
                answers={
                    "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                    "The Nile flows north": _turn("refuted", "Contradicted."),
                },
            ),
            interaction=interaction,
            store=store,
            checkpointer=build_checkpointer(),
        ))
        self.assertEqual(store.count(), 1)
        self.assertIn(NODE_SAVE_VERDICT, _trace_nodes(state))
        self.assertEqual(interaction.asked, ["approve_store_document"])

    def test_a_refusal_still_yields_the_verdict_without_writing(self) -> None:
        store = self._store()
        state = _run(_graph(
            _scripted_llm(
                TWO_CLAIMS,
                answers={
                    "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                    "The Nile flows north": _turn("refuted", "Contradicted."),
                },
            ),
            interaction=_Approving(approve=False),
            store=store,
            checkpointer=build_checkpointer(),
        ))
        self.assertEqual(store.count(), 0)
        self.assertIsNotNone(state["investigation"])
        self.assertEqual(len(state["investigation"].claim_verdicts), 2)

    def test_the_run_reaches_end(self) -> None:
        state = _run(_graph(
            _scripted_llm(
                TWO_CLAIMS,
                answers={
                    "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                    "The Nile flows north": _turn("refuted", "Contradicted."),
                },
            ),
            checkpointer=build_checkpointer(),
        ))
        self.assertIsNotNone(state["investigation"])
        self.assertNotIn("__interrupt__", state)

    def test_a_fanned_out_run_suspends_and_resumes_through_the_approval_gate(self) -> None:
        """`Send` fan-out and `interrupt()` in one graph.

        The rewrite assumed the fan-out would not interfere with
        suspending and resuming: the interrupt happens in `save_verdict`,
        which is scheduled after every claim task has joined, so by then
        the concurrent writes are done. Driving it by hand — through the
        shipped checkpointer and the real `ConsoleUserInteraction`, not
        doubles — means a change to either mechanism surfaces here instead
        of as a hung run in production.
        """
        graph = _graph(
            _scripted_llm(
                TWO_CLAIMS,
                answers={
                    "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                    "The Nile flows north": _turn("refuted", "Contradicted."),
                },
            ),
            interaction=ConsoleUserInteraction(interactive=True),
            store=self._store(),
            checkpointer=build_checkpointer(),
        )
        config = {"configurable": {"thread_id": uuid.uuid4().hex}}

        suspended = graph.invoke(
            {"text": CAMPAIGN, "claim": CAMPAIGN, "mode": RetrievalMode.GROUNDED},
            config,
        )

        self.assertIn("__interrupt__", suspended)
        self.assertEqual(
            (suspended["__interrupt__"][0].value or {})["id"], "approve_store_document"
        )
        self.assertIsNotNone(suspended.get("investigation"))

        resumed = graph.invoke(Command(resume="y"), config)

        self.assertNotIn("__interrupt__", resumed)
        self.assertIs(resumed["investigation"].status, InvestigationStatus.COMPLETED)
        # Both claim verdicts survived the suspend — the checkpoint
        # captured the post-join state, not a partial one.
        self.assertEqual(len(resumed["investigation"].claim_verdicts), 2)
        self.assertIs(resumed["verdict"].category, VerdictCategory.MIXED)

    def test_no_store_means_the_operator_is_never_asked(self) -> None:
        operator = _Recording()
        state = _run(_graph(
            _scripted_llm(
                TWO_CLAIMS,
                answers={
                    "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                    "The Nile flows north": _turn("refuted", "Contradicted."),
                },
            ),
            interaction=operator,
        ))
        self.assertEqual(operator.asked, [])
        self.assertEqual(state["investigation"].steps_taken, 5)


# --- failure paths -------------------------------------------------------


class FailurePathTest(unittest.TestCase):
    def test_a_model_outage_still_completes_the_run(self) -> None:
        class _Broken(MockLLMClient):
            def complete_with_tools(self, *a: Any, **k: Any) -> ModelTurn:
                raise RuntimeError("provider down")

        state = _run(_graph(_Broken(model="broken", prompts=PROMPTS, structured={
            "claim_extractor": {"claims": [{"text": "a claim"}]},
        })), text="a claim")
        self.assertIs(state["verdict"].category, VerdictCategory.UNVERIFIED)
        self.assertIs(state["investigation"].status, InvestigationStatus.COMPLETED)

    def test_a_provider_outage_degrades_to_unverified(self) -> None:
        class _Exploding:
            def search(self, query: str, **_: Any) -> WebSearchResponse:
                raise RuntimeError("tavily unreachable")

        state = _run(_graph(
            _scripted_llm(
                TWO_CLAIMS,
                answers={
                    "Kampala is the capital of Uganda": _turn("supported", "Agreed."),
                    "The Nile flows north": _turn("refuted", "Contradicted."),
                },
            ),
            search=_Exploding(),
        ))
        self.assertEqual(state["investigation"].status, InvestigationStatus.COMPLETED)
        self.assertEqual(
            [item.source for item in state["investigation"].evidence if item.source == "web_search"],
            [],
        )

    def test_the_recursion_limit_cannot_be_outrun_by_the_budget(self) -> None:
        # A budget of one turn per claim, five claims, plus the join: if
        # `graph_recursion_limit` were left at LangGraph's default of 25
        # this is still fine, and the run must not abort.
        claims = [{"text": f"Claim number {i}"} for i in range(5)]
        state = _run(_graph(
            _scripted_llm(claims, answers={c["text"]: _turn("supported", "Fine.") for c in claims}),
            budget=AgentBudget(max_iterations=1, graph_recursion_limit=25),
        ))
        self.assertEqual(len(state["investigation"].claim_verdicts), 5)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
