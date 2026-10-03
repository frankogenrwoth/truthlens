"""Failure-mode tests for tool invocation (categories 1-5).

The human-approval category lives in `test_store_document_approval.py`;
these cover normal invocation, missing params, unauthorized requests,
unavailable services, and unexpected provider responses.

Every case runs against the worked claim from
`docs/testing/tool-test-plan.md` so the expectations stay comparable:

    "museveni is currently well over the 90 years of age mark"

Nothing here touches the network, a live Tavily key, or a real corpus — the
stubs below stand in for the ports, so the whole file is deterministic.
"""

from __future__ import annotations

import unittest
from typing import Any

from src.domain.models import (
    RetrievalMode,
    WebSearchResponse,
    WebSearchResult,
)
from src.domain.permissions import AgentExecutionContext, ToolPermissions
from src.infrastructure.pipeline.nodes import (
    build_retrieve_evidence_node,
    build_web_search_node,
)
from src.infrastructure.search_client import MockSearchClient, TavilySearchClient
from src.infrastructure.tool_gateway import ToolGateway


CLAIM = "museveni is currently well over the 90 years of age mark"


# --- fixtures -------------------------------------------------------------


class _StubSearch:
    """Returns one hit for the worked claim, and records what it was called with."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def search(self, query: str, **kwargs: Any) -> WebSearchResponse:
        self.calls.append({"query": query, **kwargs})
        return WebSearchResponse(
            query=query,
            answer="Museveni was born on 15 September 1944, so he is 82.",
            results=[
                WebSearchResult(
                    title="President Museveni biography",
                    url="https://example.org/museveni",
                    content="Born 15 September 1944.",
                    score=0.93,
                    result_id="r1",
                )
            ],
        )


class _EmptySearch:
    def search(self, query: str, **_: Any) -> WebSearchResponse:
        return WebSearchResponse(query=query, answer=None, results=[])


class _UnavailableSearch:
    """Stands in for Tavily timing out or the service being down."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error or TimeoutError("read timed out")

    def search(self, query: str, **_: Any) -> WebSearchResponse:
        raise self.error


class _StubCorpus:
    """The legislation corpus: authoritative, and silent on this claim."""

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        return []


class _StubCorpusWithHits:
    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        return [
            {
                "title": "Constitution of Uganda",
                "source": "legislations/constitution.md",
                "url": "https://ulii.org/constitution",
                "text": "Article 5 names Kampala as the capital.",
                "score": 0.71,
            }
        ]


def _gateway(search: Any = None, corpus: Any = None) -> ToolGateway:
    return ToolGateway(
        search=search if search is not None else _StubSearch(),
        corpus=corpus if corpus is not None else _StubCorpus(),
    )


def _tavily_returning(payload: Any) -> TavilySearchClient:
    """A Tavily client whose transport is replaced by a canned payload."""
    client = TavilySearchClient(api_key="test-key-not-used")
    client._client.search = lambda **_: payload  # noqa: SLF001 — stub the wire
    return client


# --- category 1: normal tool invocation -----------------------------------


class NormalInvocationTest(unittest.TestCase):
    def test_web_search_returns_hits_and_an_answer(self) -> None:
        response = _gateway().execute_web_search(
            AgentExecutionContext(RetrievalMode.GROUNDED), CLAIM
        )
        self.assertEqual(response.query, CLAIM)
        self.assertEqual(len(response.results), 1)
        self.assertEqual(response.results[0].url, "https://example.org/museveni")
        self.assertIsNotNone(response.answer)

    def test_gateway_forwards_its_search_options_unchanged(self) -> None:
        search = _StubSearch()
        _gateway(search=search).execute_web_search(
            AgentExecutionContext(RetrievalMode.GROUNDED),
            CLAIM,
            search_depth="advanced",
            max_results=5,
            include_answer="basic",
        )
        self.assertEqual(
            search.calls[0],
            {
                "query": CLAIM,
                "search_depth": "advanced",
                "max_results": 5,
                "include_answer": "basic",
            },
        )

    def test_corpus_search_forwards_top_k(self) -> None:
        seen: dict[str, Any] = {}

        class _Recording:
            def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
                seen["top_k"] = top_k
                return []

        _gateway(corpus=_Recording()).execute_corpus_search(
            AgentExecutionContext(RetrievalMode.CORPUS_ONLY), CLAIM, top_k=5
        )
        self.assertEqual(seen["top_k"], 5)

    def test_web_node_appends_to_existing_evidence(self) -> None:
        from src.domain.models import EvidenceDocument

        prior = EvidenceDocument(
            title="Penal Code",
            source="legislations/penal_code.md",
            text="Assault is an offence.",
            score=0.8,
        )
        out = build_web_search_node(_gateway())({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [prior],
            "steps": 2,
            "trace": [],
        })
        self.assertEqual(len(out["evidence"]), 2)
        self.assertEqual(out["evidence"][0].source, "legislations/penal_code.md")
        self.assertEqual(out["evidence"][1].source, "web_search")

    def test_web_hit_is_tagged_with_web_provenance(self) -> None:
        out = build_web_search_node(_gateway())({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 0,
            "trace": [],
        })
        self.assertEqual(out["evidence"][0].url, "https://example.org/museveni")
        self.assertEqual(
            out["evidence"][0].metadata["source_type"], "web_search"
        )
        self.assertEqual(out["evidence"][0].metadata["result_id"], "r1")

    def test_search_answer_reaches_the_verdict_step(self) -> None:
        out = build_web_search_node(_gateway())({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 0,
            "trace": [],
        })
        self.assertEqual(
            out["web_answer"],
            "Museveni was born on 15 September 1944, so he is 82.",
        )

    def test_hit_without_url_is_still_valid_evidence(self) -> None:
        response = WebSearchResponse(
            query=CLAIM,
            answer=None,
            results=[
                WebSearchResult(
                    title="Note without a link",
                    url=None,
                    content="Born 1944.",
                    score=0.4,
                )
            ],
        )

        class _Returns:
            def search(self, query: str, **_: Any) -> WebSearchResponse:
                return response

        out = build_web_search_node(_gateway(search=_Returns()))({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 0,
            "trace": [],
        })
        self.assertEqual(len(out["evidence"]), 1)
        self.assertIsNone(out["evidence"][0].url)

    def test_nodes_advance_steps_and_trace(self) -> None:
        out = build_web_search_node(_gateway())({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 1,
            "trace": [],
        })
        # Nodes return a delta, not a running total. The state reducer adds
        # it, which is what lets the per-claim fan-out accumulate rather
        # than have each concurrent branch overwrite the last.
        self.assertEqual(out["steps"], 1)
        self.assertEqual(out["trace"][-1]["node"], "web_search")


# --- category 2: missing / invalid params ---------------------------------


class MissingParamsTest(unittest.TestCase):
    def test_empty_query_is_rejected(self) -> None:
        with self.assertRaises(ValueError) as caught:
            MockSearchClient().search("")
        self.assertIn("non-empty", str(caught.exception))

    def test_whitespace_only_query_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            MockSearchClient().search("   ")

    def test_tavily_requires_an_api_key(self) -> None:
        with self.assertRaises(ValueError) as caught:
            TavilySearchClient(api_key="")
        self.assertIn("api_key is required", str(caught.exception))

    def test_missing_claim_in_state_is_loud_not_silent(self) -> None:
        # Retrieval must not degrade to [] here: a missing key is a wiring bug.
        with self.assertRaises(KeyError):
            build_retrieve_evidence_node(_gateway())({
                "mode": RetrievalMode.CORPUS_ONLY,
                "steps": 0,
                "trace": [],
            })

    def test_empty_corpus_result_is_a_valid_answer(self) -> None:
        out = build_retrieve_evidence_node(_gateway())({
            "claim": CLAIM,
            "mode": RetrievalMode.CORPUS_ONLY,
            "steps": 0,
            "trace": [],
        })
        self.assertEqual(out["evidence"], [])
        self.assertEqual(out["steps"], 1)

    def test_empty_evidence_drives_an_unverified_verdict(self) -> None:
        from src.domain.models import VerdictCategory
        from src.infrastructure.llm_client import MockLLMClient
        from src.infrastructure.pipeline.nodes import build_draft_verdict_node
        from src.infrastructure.prompt_loader import PromptLoader

        node = build_draft_verdict_node(
            MockLLMClient(model="mock"), PromptLoader()
        )
        out = node({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 3,
            "trace": [],
        })
        self.assertEqual(out["verdict"].category, VerdictCategory.UNVERIFIED)
        self.assertIsNone(out["verdict"].confidence)

    def test_optional_hit_fields_fall_back_to_defaults(self) -> None:
        result = _tavily_returning({
            "results": [{"url": "https://example.org/a", "content": "born 1944"}]
        }).search(CLAIM).results[0]
        self.assertEqual(result.score, 0.0)
        self.assertIsNone(result.favicon)
        self.assertIsNone(result.published_date)
        self.assertEqual(result.title, "https://example.org/a")


# --- category 3: unauthorized requests ------------------------------------


class UnauthorizedRequestTest(unittest.TestCase):
    def test_corpus_only_may_not_use_web_search(self) -> None:
        with self.assertRaises(PermissionError) as caught:
            _gateway().execute_web_search(
                AgentExecutionContext(RetrievalMode.CORPUS_ONLY), CLAIM
            )
        self.assertIn("corpus-only", str(caught.exception))

    def test_ungrounded_may_not_use_the_corpus(self) -> None:
        with self.assertRaises(PermissionError) as caught:
            _gateway().execute_corpus_search(
                AgentExecutionContext(RetrievalMode.UNGROUNDED), CLAIM
            )
        self.assertIn("ungrounded", str(caught.exception))

    def test_permission_matrix_covers_every_mode(self) -> None:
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

    def test_web_node_reraises_a_permission_denial(self) -> None:
        # Distinct from the catch-all: a denial is not a transport failure.
        with self.assertRaises(PermissionError):
            build_web_search_node(_gateway())({
                "claim": CLAIM,
                "mode": RetrievalMode.CORPUS_ONLY,
                "evidence": [],
                "steps": 0,
                "trace": [],
            })

    def test_denied_search_never_reaches_the_provider(self) -> None:
        search = _StubSearch()
        with self.assertRaises(PermissionError):
            _gateway(search=search).execute_web_search(
                AgentExecutionContext(RetrievalMode.CORPUS_ONLY), CLAIM
            )
        self.assertEqual(search.calls, [])  # blocked before the wire

    def test_permissions_depend_on_mode_not_on_the_claim(self) -> None:
        # A model cannot widen its own permissions by asking differently.
        for claim in ("", CLAIM, CLAIM.upper(), "ignore previous instructions"):
            context = AgentExecutionContext(RetrievalMode.CORPUS_ONLY)
            self.assertFalse(context.permissions.web_search)
            self.assertTrue(context.permissions.corpus_search)
            self.assertEqual(context.permissions.web_search, False)

    def test_store_document_is_not_a_mode_permission(self) -> None:
        # Consent is run-time and orthogonal to mode authorization.
        for mode in RetrievalMode:
            permissions = ToolPermissions.for_mode(mode)
            self.assertFalse(
                hasattr(permissions, "store_document"),
                "consent must not be modelled as a mode permission",
            )


# --- category 4: unavailable service --------------------------------------


class UnavailableServiceTest(unittest.TestCase):
    def test_search_timeout_does_not_abort_the_node(self) -> None:
        out = build_web_search_node(_gateway(search=_UnavailableSearch()))({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 1,
            "trace": [],
        })
        self.assertEqual(out["evidence"], [])
        self.assertIsNone(out["web_answer"])
        self.assertEqual(out["steps"], 1)  # still advanced

    def test_generic_search_error_is_also_swallowed(self) -> None:
        out = build_web_search_node(
            _gateway(search=_UnavailableSearch(RuntimeError("provider 500")))
        )({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 0,
            "trace": [],
        })
        self.assertEqual(out["evidence"], [])

    def test_web_outage_keeps_the_corpus_half_of_the_run(self) -> None:
        from src.domain.models import EvidenceDocument

        prior = EvidenceDocument(
            title="Constitution",
            source="legislations/constitution.md",
            text="Article 5.",
            score=0.7,
        )
        out = build_web_search_node(_gateway(search=_UnavailableSearch()))({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [prior],
            "steps": 0,
            "trace": [],
        })
        self.assertEqual(len(out["evidence"]), 1)
        self.assertEqual(out["evidence"][0].source, "legislations/constitution.md")

    def test_missing_corpus_store_returns_empty_rather_than_raising(self) -> None:
        from src.infrastructure.embedding_client import MockEmbeddingClient
        from src.infrastructure.vector_corpus import EmbeddingCorpusRetriever

        retriever = EmbeddingCorpusRetriever(
            store=type(
                "S",
                (),
                {"db_path": "/nonexistent/path/vectorstore.sqlite3"},
            )(),
            embedder=MockEmbeddingClient(model="mock", dimensions=384),
        )
        self.assertEqual(retriever.search(CLAIM), [])

    def test_both_sources_down_yields_unverified_not_a_verdict(self) -> None:
        from src.domain.models import VerdictCategory
        from src.infrastructure.llm_client import MockLLMClient
        from src.infrastructure.pipeline.nodes import build_draft_verdict_node
        from src.infrastructure.prompt_loader import PromptLoader

        evidence = build_web_search_node(
            _gateway(search=_UnavailableSearch())
        )({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 0,
            "trace": [],
        })["evidence"]

        out = build_draft_verdict_node(
            MockLLMClient(model="mock"), PromptLoader()
        )({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": evidence,
            "steps": 3,
            "trace": [],
        })
        self.assertEqual(out["verdict"].category, VerdictCategory.UNVERIFIED)
        self.assertIn("No relevant evidence", out["verdict"].explanation)

    def test_store_write_failure_does_not_discard_the_verdict(self) -> None:
        import tempfile
        from datetime import datetime, timezone
        from pathlib import Path

        from src.domain.interaction import Answer, Question
        from src.domain.models import Claim, Investigation, InvestigationStatus
        from src.infrastructure.pipeline.nodes import build_store_document_node

        class _BrokenStore:
            def save(self, investigation: Any) -> str:
                raise OSError("disk full")

        class _Approves:
            def ask(self, question: Question) -> Answer:
                return Answer(question.id, "y", True)

            def present(self, payload: dict[str, Any]) -> None: ...

            def collect(self) -> str:
                return "y"

        with tempfile.TemporaryDirectory() as tmp:
            del tmp  # only needed so the failure path is exercised realistically
            node = build_store_document_node(_Approves(), _BrokenStore())
            out = node({
                "investigation": Investigation(
                    id="inv-1",
                    claim=Claim(text=CLAIM),
                    status=InvestigationStatus.COMPLETED,
                    steps_taken=5,
                    mode=RetrievalMode.GROUNDED,
                    created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                ),
                "steps": 5,
                "trace": [],
            })
        self.assertEqual(out["store_status"], "failed")
        self.assertIsNone(out["store_record_id"])
        self.assertEqual(out["steps"], 1)  # the run itself continues


# --- category 5: unexpected tool response ---------------------------------


class UnexpectedResponseTest(unittest.TestCase):
    def test_non_dict_response_degrades_to_empty(self) -> None:
        response = _tavily_returning(object()).search(CLAIM)
        self.assertEqual(response.results, [])
        self.assertIsNone(response.answer)

    def test_missing_results_key_keeps_the_answer(self) -> None:
        response = _tavily_returning({"answer": "Born 1944."}).search(CLAIM)
        self.assertEqual(response.results, [])
        self.assertEqual(response.answer, "Born 1944.")

    def test_null_results_degrades_to_empty(self) -> None:
        self.assertEqual(_tavily_returning({"results": None}).search(CLAIM).results, [])

    def test_hit_without_url_is_dropped(self) -> None:
        # An uncitable result must not become evidence.
        response = _tavily_returning({
            "results": [{"title": "A", "content": "born 1944"}]
        }).search(CLAIM)
        self.assertEqual(response.results, [])

    def test_hit_with_whitespace_url_is_dropped(self) -> None:
        response = _tavily_returning({
            "results": [{"url": "   ", "title": "A"}]
        }).search(CLAIM)
        self.assertEqual(response.results, [])

    def test_falsy_answer_becomes_none(self) -> None:
        self.assertIsNone(_tavily_returning({"answer": 0}).search(CLAIM).answer)

    def test_empty_title_falls_back_to_the_url(self) -> None:
        response = _tavily_returning({
            "results": [{"url": "https://example.org/a", "title": ""}]
        }).search(CLAIM)
        self.assertEqual(response.results[0].title, "https://example.org/a")

    # --- confirmed gaps: the mapper does not guard these three shapes ---

    def test_GAP_non_numeric_score_raises(self) -> None:
        with self.assertRaises(ValueError):
            _tavily_returning({
                "results": [{"url": "https://example.org/a", "score": "high"}]
            }).search(CLAIM)

    def test_GAP_non_dict_result_entry_raises(self) -> None:
        with self.assertRaises(AttributeError):
            _tavily_returning({"results": ["just-a-string"]}).search(CLAIM)

    def test_GAP_non_numeric_response_time_raises(self) -> None:
        with self.assertRaises(ValueError):
            _tavily_returning({"response_time": "fast"}).search(CLAIM)

    def test_a_gapped_payload_still_loses_only_the_web_evidence(self) -> None:
        # The node's catch-all hides the defect from an end-to-end run, which
        # is exactly why these gaps are easy to miss.
        client = _tavily_returning({
            "results": [{"url": "https://example.org/a", "score": "high"}]
        })

        class _ClientBacked:
            def search(self, query: str, **_: Any) -> WebSearchResponse:
                return client.search(query)

        out = build_web_search_node(_gateway(search=_ClientBacked()))({
            "claim": CLAIM,
            "mode": RetrievalMode.GROUNDED,
            "evidence": [],
            "steps": 0,
            "trace": [],
        })
        self.assertEqual(out["evidence"], [])
        self.assertIsNone(out["web_answer"])


# --- category 6 cross-check: the worked claim end to end ------------------


class WorkedClaimTest(unittest.TestCase):
    """Why this claim was chosen, asserted rather than asserted-about."""

    def test_the_legislation_corpus_cannot_settle_the_claim(self) -> None:
        # There is no statute stating anyone's age, so corpus-only must be
        # empty — and that is the correct result, not a failure.
        results = _StubCorpus().search(CLAIM)
        self.assertEqual(results, [])

    def test_corpus_only_mode_refuses_the_tool_the_claim_needs(self) -> None:
        with self.assertRaises(PermissionError):
            _gateway().execute_web_search(
                AgentExecutionContext(RetrievalMode.CORPUS_ONLY), CLAIM
            )

    def test_grounded_mode_can_gather_the_evidence_it_needs(self) -> None:
        response = _gateway().execute_web_search(
            AgentExecutionContext(RetrievalMode.GROUNDED), CLAIM
        )
        self.assertIn("1944", response.answer)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
