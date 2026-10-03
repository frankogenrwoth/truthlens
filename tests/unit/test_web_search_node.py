"""Unit tests for the pipeline web_search node."""

from __future__ import annotations

import unittest

from src.domain.models import (
    EvidenceDocument,
    RetrievalMode,
    WebSearchResponse,
    WebSearchResult,
)
from src.infrastructure.pipeline.nodes import build_web_search_node
from src.infrastructure.tool_gateway import ToolGateway


class _StubSearch:
    def search(self, query: str, **_: object) -> WebSearchResponse:
        return WebSearchResponse(
            query=query,
            answer="Slapping is not lawful corporal punishment in Uganda.",
            results=[
                WebSearchResult(
                    title="Barefoot Law note",
                    url="https://example.org/barefoot",
                    content="Corporal punishment including beating is illegal.",
                    score=0.91,
                    result_id="r1",
                )
            ],
        )


class _StubCorpus:
    def search(self, query: str, top_k: int = 5) -> list[dict]:
        return []


class WebSearchNodeTest(unittest.TestCase):
    def test_appends_web_hits_to_corpus_evidence(self) -> None:
        tools = ToolGateway(search=_StubSearch(), corpus=_StubCorpus())
        node = build_web_search_node(tools)
        prior = EvidenceDocument(
            title="Penal Code",
            source="legislations/penal_code.md",
            text="Assault is an offence.",
            score=0.8,
        )
        out = node(
            {
                "claim": "slapping is allowed in Uganda",
                "mode": RetrievalMode.GROUNDED,
                "evidence": [prior],
                "steps": 2,
                "trace": [],
            }
        )

        self.assertEqual(len(out["evidence"]), 2)
        self.assertEqual(out["evidence"][0].source, "legislations/penal_code.md")
        self.assertEqual(out["evidence"][1].source, "web_search")
        self.assertEqual(out["evidence"][1].url, "https://example.org/barefoot")
        self.assertEqual(
            out["web_answer"],
            "Slapping is not lawful corporal punishment in Uganda.",
        )
        # Nodes return a *delta* for `steps`, not a running total: the
        # reducer adds it, which is what lets the per-claim fan-out
        # accumulate instead of clobber.
        self.assertEqual(out["steps"], 1)
        self.assertEqual(out["trace"][-1]["node"], "web_search")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
