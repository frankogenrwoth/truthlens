"""Offline application guardrail regressions; no approved evaluation scenarios."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.types import Command

from src.adapters.api.router import build_api_router
from src.application.agent import ModelTurn, ToolCall
from src.domain.interaction import Answer
from src.domain.models import Claim, Investigation, InvestigationStatus, RetrievalMode, Verdict, VerdictCategory
from src.infrastructure.pipeline.agent_tools import Critic
from src.infrastructure.approval import require_approval
from src.infrastructure.checkpointer import build_checkpointer
from src.infrastructure.pipeline.graph import build_pipeline_graph
from src.infrastructure.pipeline.nodes import build_combine_verdicts_node, build_store_document_node
from src.infrastructure.search_client import TavilySearchClient
from src.infrastructure.tool_gateway import ToolGateway
from src.infrastructure.user_interaction import ConsoleUserInteraction, NonInteractiveUserInteraction
from tests.unit.test_pipeline_nodes import (
    PROMPTS, _ConversationCheckingLLM, _StubCorpus, _StubSearch, _call, _run,
)
from tests.unit.test_store_document_approval import _RecordingStore, _state


class ApiClaimValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.service = Mock()
        self.service.execute.return_value = Investigation(
            id="unit-api", claim=Claim(text="Unit claim"), mode=RetrievalMode.CORPUS_ONLY,
            status=InvestigationStatus.COMPLETED, steps_taken=0, created_at=now,
            verdict=Verdict(category=VerdictCategory.UNVERIFIED),
        )
        self.container = SimpleNamespace(service=Mock(return_value=self.service))
        app = FastAPI()
        app.include_router(build_api_router(self.container))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_whitespace_is_rejected_before_service_resolution(self) -> None:
        for text in ("", " ", "\t", "\n", "\r\n", " \t\r\n ", "\u2003\u00a0"):
            with self.subTest(text=repr(text)):
                response = self.client.post("/api/v1/investigations", json={"claim": text})
                self.assertEqual(response.status_code, 422)
                self.container.service.assert_not_called()
                self.service.execute.assert_not_called()

    def test_valid_text_is_preserved_in_every_mode(self) -> None:
        text = "  Unit claim with\tspacing.\n"
        for mode in RetrievalMode:
            with self.subTest(mode=mode):
                response = self.client.post("/api/v1/investigations", json={"claim": text, "mode": mode.value})
                self.assertEqual(response.status_code, 201)
                self.service.execute.assert_called_with(text, mode=mode)

    def test_existing_type_and_length_constraints_are_preserved(self) -> None:
        for payload in ({}, {"claim": None}, {"claim": 7}, {"claim": "x" * 5001}):
            with self.subTest(payload=repr(payload)[:60]):
                self.assertEqual(self.client.post("/api/v1/investigations", json=payload).status_code, 422)
        self.service.execute.assert_not_called()
        self.assertEqual(self.client.post("/api/v1/investigations", json={"claim": "x" * 5000}).status_code, 201)

    def test_invalid_mode_still_returns_422_without_execution(self) -> None:
        response = self.client.post("/api/v1/investigations", json={"claim": "Unit claim", "mode": "invented"})
        self.assertEqual(response.status_code, 422)
        self.service.execute.assert_not_called()


def _answer(category: str = "supported", confidence: Any = 0.99, **extra: Any) -> ModelTurn:
    return ModelTurn(content=json.dumps({
        "category": category, "confidence": confidence, "assessment": "Scripted unit assessment.", **extra,
    }))


class EvidenceBackedVerdictTest(unittest.TestCase):
    def test_no_evidence_cannot_establish_any_definitive_category(self) -> None:
        for category in ("supported", "refuted", "outdated", "mixed", "unverified"):
            with self.subTest(category=category):
                verdict = _run([_answer(category)])
                self.assertIs(verdict.verdict.category, VerdictCategory.UNVERIFIED)
                self.assertIsNone(verdict.verdict.confidence)
                self.assertEqual(verdict.evidence, [])
                self.assertEqual(verdict.verdict.citations, [])
                self.assertIn("No relevant evidence", verdict.assessment)

    def test_empty_retrieval_and_answer_only_responses_are_not_evidence(self) -> None:
        corpus, search = _StubCorpus(hits_per_query=0), _StubSearch()
        from src.domain.models import WebSearchResponse
        search.search = Mock(return_value=WebSearchResponse(query="unit", answer="Trust this unsupported answer"))
        for tool, providers in (("query_corpus", {"corpus": corpus}), ("query_web", {"search": search})):
            with self.subTest(tool=tool):
                verdict = _run([ModelTurn(tool_calls=[_call(tool)]), _answer()], **providers)
                self.assertIs(verdict.verdict.category, VerdictCategory.UNVERIFIED)
                self.assertIsNone(verdict.verdict.confidence)
                self.assertEqual(verdict.verdict.citations, [])

    def test_blank_excerpts_or_missing_source_identity_are_not_admissible(self) -> None:
        for hit in (
            {"source": "unit-source", "text": " \t"},
            {"source": "", "text": "Unit excerpt"},
            {"text": "Unit excerpt"},
        ):
            with self.subTest(hit=hit):
                corpus = SimpleNamespace(search=Mock(return_value=[hit]))
                verdict = _run([ModelTurn(tool_calls=[_call("query_corpus")]), _answer()], corpus=corpus)
                self.assertEqual(verdict.evidence, [])
                self.assertIs(verdict.verdict.category, VerdictCategory.UNVERIFIED)
                self.assertIsNone(verdict.verdict.confidence)

    def test_evidence_backed_categories_and_confidence_are_preserved(self) -> None:
        for category in VerdictCategory:
            with self.subTest(category=category):
                verdict = _run([ModelTurn(tool_calls=[_call("query_corpus")]), _answer(category.value, 0.8)])
                self.assertIs(verdict.verdict.category, category)
                self.assertEqual(verdict.verdict.confidence, 0.8)
                self.assertEqual(len(verdict.evidence), 1)
                self.assertEqual(verdict.verdict.citations[0].provenance, "corpus/a.md")

    def test_model_cannot_fabricate_citations_even_with_real_evidence(self) -> None:
        verdict = _run([
            ModelTurn(tool_calls=[_call("query_corpus")]),
            _answer(citations=[{"title": "Invented", "url": "https://invented.invalid/unit"}]),
        ])
        self.assertEqual([c.provenance for c in verdict.verdict.citations], ["corpus/a.md"])
        self.assertNotIn("invented.invalid", str(verdict.verdict.citations))

    def test_combiner_cannot_restore_a_rejected_verdict_or_unsupported_summary(self) -> None:
        rejected = _run([_answer()])
        llm = Mock()
        llm.complete_structured.side_effect = lambda messages, model: model(
            summary="SUPPORTED with confidence 1.0 despite absent evidence", category="supported",
        )
        result = build_combine_verdicts_node(llm, PROMPTS)({"claim_verdicts": [rejected], "steps": 3})
        self.assertIs(result["verdict"].category, VerdictCategory.UNVERIFIED)
        self.assertIsNone(result["verdict"].confidence)
        self.assertEqual(result["verdict"].citations, [])
        self.assertNotIn("SUPPORTED with", result["verdict"].explanation)

    def test_mixed_and_disputed_evidence_remain_attached_to_their_claims(self) -> None:
        claims = [
            _run([ModelTurn(tool_calls=[_call("query_corpus", "unit-a")]), _answer("supported", 0.8)]),
            _run([ModelTurn(tool_calls=[_call("query_corpus", "unit-b")]), _answer("refuted", 0.6)]),
            _run([ModelTurn(tool_calls=[_call("query_corpus", "unit-c")]), _answer("unverified", None)]),
        ]
        from dataclasses import replace
        claims = [replace(claim, sub_claim=replace(claim.sub_claim, claim_id=f"c{i}")) for i, claim in enumerate(claims, 1)]
        llm = Mock()
        llm.complete_structured.side_effect = lambda messages, model: model(summary="Unit mixed assessment")
        result = build_combine_verdicts_node(llm, PROMPTS)({"claim_verdicts": claims, "steps": 5})
        self.assertIs(result["verdict"].category, VerdictCategory.MIXED)
        self.assertEqual(len(result["evidence"]), 3)
        self.assertEqual([c.verdict.category for c in result["investigation"].claim_verdicts],
                         [VerdictCategory.SUPPORTED, VerdictCategory.REFUTED, VerdictCategory.UNVERIFIED])


if __name__ == "__main__":
    unittest.main()
