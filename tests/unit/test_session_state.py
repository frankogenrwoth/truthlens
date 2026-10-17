"""Offline Task 23 regressions; case-history retrieval is disabled here."""

from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, current_thread
from typing import Any
from unittest.mock import patch

from langgraph.types import Command

from src.adapters.langchain_text_adapter import LangChainTextAdapter
from src.application.agent import ModelTurn
from src.domain.models import ClaimAnalysis, RetrievalMode
from src.infrastructure.checkpointer import build_checkpointer
from src.infrastructure.investigation_store import SqliteInvestigationStore
from src.infrastructure.llm_client import MockLLMClient
from src.infrastructure.pipeline.graph import build_pipeline_graph
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway
from src.infrastructure.user_interaction import ConsoleUserInteraction, NonInteractiveUserInteraction


CLAIMS = [
    {"text": "Kampala is the capital of Uganda", "entities": ["Kampala", "Uganda"],
     "source_span": "Kampala is the capital of Uganda.", "search_hints": ["Uganda capital"]},
    {"text": "The Nile flows north", "entities": ["Nile"], "search_hints": ["Nile direction"]},
]
TEXT = ". ".join(claim["text"] for claim in CLAIMS)
PROMPTS = PromptLoader()


class _LLM(MockLLMClient):
    def __init__(self, claims: list[dict[str, Any]]) -> None:
        super().__init__(
            model="mock", prompts=PROMPTS,
            structured={"claim_extractor": {"claims": claims},
                        "verdict_combiner": {"summary": "Synthetic test assessment."}},
            script=[(f'"{claim["text"]}"', ModelTurn(content=(
                '{"category":"unverified","assessment":"No evidence requested."}'
            ))) for claim in claims],
        )
        self.structured_types: list[str] = []

    def complete_structured(self, messages: Any, response_model: Any, **kwargs: Any) -> Any:
        self.structured_types.append(response_model.__name__)
        return super().complete_structured(messages, response_model, **kwargs)


class _Store:
    def __init__(self, *, fail: bool = False) -> None:
        self.saved: list[Any] = []
        self.fail = fail

    def save(self, investigation: Any) -> str:
        if self.fail:
            raise RuntimeError("synthetic storage failure")
        self.saved.append(investigation)
        return investigation.id


class _Operator(ConsoleUserInteraction):
    def __init__(self, *answers: str) -> None:
        super().__init__(interactive=True)
        self.answers = iter(answers)

    def present(self, payload: Any) -> None:
        pass

    def collect(self) -> str:
        return next(self.answers)


class _NoRetrieval:
    def search(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("These session fixtures never request retrieval")


def _graph(*, saver: Any = None, store: Any = None, interaction: Any = None,
           llm: Any = None) -> Any:
    return build_pipeline_graph(
        llm or _LLM(CLAIMS), PROMPTS,
        ToolGateway(search=_NoRetrieval(), corpus=_NoRetrieval()),
        interaction=interaction or NonInteractiveUserInteraction(),
        store=store, checkpointer=saver, historical_memory_enabled=False,
    )


def _adapter(*, saver: Any = None, store: Any = None, interaction: Any = None,
             llm: Any = None) -> LangChainTextAdapter:
    return LangChainTextAdapter(
        llm=llm or _LLM(CLAIMS), prompts=PROMPTS,
        tools=ToolGateway(search=_NoRetrieval(), corpus=_NoRetrieval()),
        interaction=interaction, store=store, checkpointer=saver,
        approval_enabled=True, historical_memory_enabled=False,
    )


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _initial() -> dict[str, Any]:
    return {"text": TEXT, "claim": TEXT, "mode": RetrievalMode.CORPUS_ONLY}


class EntityAndReducerStateTest(unittest.TestCase):
    def test_entities_survive_fanout_verdict_aggregate_and_sqlite_in_all_modes(self) -> None:
        expected = [claim["entities"] for claim in CLAIMS]
        for mode in RetrievalMode:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                store = SqliteInvestigationStore(Path(directory) / "isolated.db")
                try:
                    state = _graph(store=store).invoke({**_initial(), "mode": mode})
                    self.assertEqual([c.entities for c in state["sub_claims"]], expected)
                    self.assertEqual([v.sub_claim.entities for v in state["claim_verdicts"]], expected)
                    investigation = state["investigation"]
                    self.assertEqual([c.entities for c in investigation.sub_claims], expected)
                    self.assertEqual([c.search_hints for c in investigation.sub_claims],
                                     [claim["search_hints"] for claim in CLAIMS])
                    store.close()
                    loaded = store.get(investigation.id)
                    self.assertEqual(loaded, investigation)
                    self.assertEqual([v.sub_claim.entities for v in loaded.claim_verdicts], expected)
                finally:
                    store.close()


if __name__ == "__main__":
    unittest.main()
