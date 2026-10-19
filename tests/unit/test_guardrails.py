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


if __name__ == "__main__":
    unittest.main()
