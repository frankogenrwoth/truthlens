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

from src.application.interfaces import CorpusPort, LLMPort, Message, PromptStore
from src.domain.models import (
    Claim,
    ClaimAnalysis,
    Evidence,
    GroundedAnswer,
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

    

    def __init__(
        self,
        *,
        llm: LLMPort,
        prompts: PromptStore,
        corpus: CorpusPort | None = None,
    ) -> None:
        self.llm = llm
        self.prompts = prompts
        self.corpus = corpus
    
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


    def execute_grounded(
        self,
        claim: str,
        *,
        top_k: int = 3,
    ) -> Investigation:
        """Investigate a claim using evidence from the controlled corpus."""

        if self.corpus is None:
            raise RuntimeError(
                "Corpus retrieval is not configured for InvestigationService."
            )

        now = datetime.now(timezone.utc)

        # Step 1: Analyse the claim using the existing Week-2 workflow.
        prompt = self.prompts.get(PROMPT_CLAIM_ANALYZER)
        analysis_messages: list[Message] = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": claim},
        ]
        analysis = self._analyze_claim(analysis_messages)

        # Step 2: Retrieve the most relevant chunks from the controlled corpus.
        results = self.corpus.search(claim, top_k=top_k)

        evidence = []
        for result in results:
            metadata = result.get("metadata") or {}
            source = str(
                result.get("source")
                or metadata.get("source")
                or metadata.get("source_org")
                or "unknown"
            )
            chunk_index = int(result.get("chunk_index", metadata.get("chunk_index", 0)))
            text = str(result.get("text") or "")
            score = float(result.get("score", 0.0))
            evidence.append(
                Evidence(
                    source=source,
                    chunk_index=chunk_index,
                    text=text,
                    score=score,
                )
            )

        # Step 3: Handle the bounded case where the corpus has no evidence.
        if not evidence:
            grounded_answer = GroundedAnswer(
                answer=(
                    "The controlled corpus does not contain enough relevant "
                    "evidence to answer this claim."
                ),
                evidence=[],
            )

            return Investigation(
                id=uuid.uuid4().hex,
                claim=Claim(text=claim),
                status=InvestigationStatus.COMPLETED,
                steps_taken=2,
                analysis=analysis,
                grounded_answer=grounded_answer,
                created_at=now,
                completed_at=datetime.now(timezone.utc),
            )

        # Step 4: Build source-labelled context from the retrieved evidence.
        context = "\n\n".join(
            (
                f"[{item.source} | chunk {item.chunk_index}]\n"
                f"{item.text}"
            )
            for item in evidence
        )

        # Step 5: Ask the LLM to answer strictly from the retrieved evidence.
        grounding_prompt = (
            "You are the grounded answering component of TruthLens.\n"
            "Answer the user's claim or question using ONLY the evidence "
            "provided below.\n"
            "Do not use outside knowledge.\n"
            "Do not invent facts that are not supported by the evidence.\n"
            "If the evidence is insufficient or conflicting, say so clearly.\n"
            "Keep the answer concise and factual.\n"
            "Refer to supporting sources using the source labels provided "
            "in the evidence.\n\n"
            f"EVIDENCE:\n{context}"
        )

        grounded_messages: list[Message] = [
            {"role": "system", "content": grounding_prompt},
            {"role": "user", "content": claim},
        ]

        answer = self.llm.complete_text(grounded_messages).strip()

        grounded_answer = GroundedAnswer(
            answer=answer,
            evidence=evidence,
        )

        return Investigation(
            id=uuid.uuid4().hex,
            claim=Claim(text=claim),
            status=InvestigationStatus.COMPLETED,
            steps_taken=3,
            analysis=analysis,
            grounded_answer=grounded_answer,
            created_at=now,
            completed_at=datetime.now(timezone.utc),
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