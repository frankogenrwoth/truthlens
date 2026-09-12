"""Use cases — InvestigationService baseline model interaction.

Week-2 baseline: accept a claim, run it through the foundation model
using the versioned `claim_analyzer` prompt, and return an
`Investigation` carrying the model's structured analysis. Evidence
retrieval, verdicts and citations arrive in later weeks.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from pydantic import BaseModel, Field

from src.application.interfaces import LLMPort, Message, PromptStore
from src.domain.models import (
    Claim,
    ClaimAnalysis,
    Investigation,
    InvestigationStatus,
)

PROMPT_CLAIM_ANALYZER = "claim_analyzer"


class ClaimAnalysisModel(BaseModel):
    """Structured schema the model must fill for claim analysis (JSON mode)."""

    claim_summary: str = ""
    entities: list[str] = Field(default_factory=list)
    propositions: list[str] = Field(default_factory=list)


class InvestigationService:
    """Runs a claim through the baseline model-interaction workflow."""

    def __init__(self, *, llm: LLMPort, prompts: PromptStore) -> None:
        self.llm = llm
        self.prompts = prompts

    def execute(self, claim: str) -> Investigation:
        """Analyse `claim` with the model and return the investigation."""
        now = datetime.now(timezone.utc)
        prompt = self.prompts.get(PROMPT_CLAIM_ANALYZER)
        messages: list[Message] = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": claim},
        ]
        analysis = self._analyze_claim(messages)
        return Investigation(
            id=uuid.uuid4().hex,
            claim=Claim(text=claim),
            status=InvestigationStatus.COMPLETED,
            steps_taken=1,
            analysis=analysis,
            created_at=now,
            completed_at=now,
        )

    def _analyze_claim(self, messages: list[Message]) -> ClaimAnalysis:
        try:
            model = self.llm.complete_structured(messages, ClaimAnalysisModel)
            return ClaimAnalysis(**model.model_dump())
        except Exception:
            # Fallback: plain-text completion + permissive JSON parse, so the
            # baseline still demonstrates model interaction if JSON mode fails.
            text = self.llm.complete_text(messages)
            return self._parse_unstructured(text)

    @staticmethod
    def _parse_unstructured(text: str) -> ClaimAnalysis:
        stripped = text.strip()
        if stripped.startswith("```"):
            stripped = stripped.strip("`")
            if stripped.lower().startswith("json"):
                stripped = stripped[4:]
            stripped = stripped.strip()
        try:
            data = json.loads(stripped)
            return ClaimAnalysis(
                claim_summary=str(data.get("claim_summary") or text.strip()),
                entities=[str(item) for item in data.get("entities", [])],
                propositions=[str(item) for item in data.get("propositions", [])],
            )
        except (json.JSONDecodeError, TypeError, ValueError):
            return ClaimAnalysis(claim_summary=text.strip())