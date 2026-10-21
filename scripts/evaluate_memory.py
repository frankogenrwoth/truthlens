"""Offline paired evaluation of the real graph and temporary SQLite history.

No application settings, production databases, or external model clients are used.
Run: .venv/Scripts/python.exe -B scripts/evaluate_memory.py
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timedelta
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.application.agent import ModelTurn, ToolCall
from src.config import AgentBudget
from src.domain.models import (
    Claim, EvidenceDocument, Investigation, InvestigationStatus, RetrievalMode,
    SourceReference, Verdict, VerdictCategory, WebSearchResponse, WebSearchResult,
)
from src.infrastructure.investigation_store import SqliteInvestigationStore
from src.infrastructure.pipeline.graph import build_pipeline_graph
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.tool_gateway import ToolGateway
from src.infrastructure.user_interaction import NonInteractiveUserInteraction

DATASET = ROOT / "docs/evaluation/week6-memory-scenarios.json"


class EvidenceModel:
    """Deterministic model that reads fresh tool payloads, not stored verdicts."""

    model = "offline-evidence-responsive"

    def __init__(self, claim: str) -> None:
        self.claim = claim
        self.transcripts: list[tuple[str, tuple[str, ...]]] = []

    def record(self, kind: str, contents: list[str]) -> None:
        self.transcripts.append((kind, tuple(contents)))

    def complete_structured(self, messages: Any, response_model: Any, **_: Any) -> Any:
        self.record(response_model.__name__, [m["content"] for m in messages])
        if response_model.__name__ == "ClaimExtractionModel":
            return response_model(claims=[{"text": self.claim}])
        if response_model.__name__ == "SummaryModel":
            return response_model(summary="Independent assessment of current tool evidence.")
        raise AssertionError(f"Unexpected schema: {response_model.__name__}")

    def complete_with_tools(self, messages: Any, *, tools: Any, **_: Any) -> ModelTurn:
        self.record("agent", [m.content for m in messages])
        used = {m.name for m in messages if m.role == "tool"}
        for spec in tools:
            if spec.name in {"query_corpus", "query_web"} and spec.name not in used:
                return ModelTurn(tool_calls=[ToolCall(
                    id=spec.name, name=spec.name, arguments={"query": self.claim},
                )])
        payload = " ".join(m.content for m in messages if m.role == "tool")
        category, confidence = "unverified", None
        if "FRESH_REFUTES" in payload:
            category, confidence = "refuted", 0.42
        elif "FRESH_SUPPORTS" in payload:
            category, confidence = "supported", 0.76
        return ModelTurn(content=json.dumps({
            "category": category, "confidence": confidence,
            "assessment": "Assessment based only on fresh tool results.",
        }))

    def complete_text(self, messages: Any, **_: Any) -> str:
        raise AssertionError("Unexpected text completion")


class FreshEvidence:
    def __init__(self, signal: str | None, *, web: bool) -> None:
        self.signal, self.web = signal, web
        self.queries: list[str] = []

    def search(self, query: str, **_: Any) -> Any:
        self.queries.append(query)
        if self.web:
            return WebSearchResponse(query=query, results=[] if self.signal is None else [
                WebSearchResult(title="Current web", url="https://current.invalid/web",
                                content=self.signal + " " + query),
            ])
        return [] if self.signal is None else [{
            "title": "Current corpus", "source": "current-corpus.md",
            "url": "https://current.invalid/corpus", "text": self.signal + " " + query,
            "score": 0.8,
        }]


class MeasuredStore:
    """Fix only the retrieval clock; delegate production retrieval and storage."""

    def __init__(self, store: SqliteInvestigationStore, now: datetime, fail: bool) -> None:
        self.store, self.now, self.fail = store, now, fail
        self.calls = 0
        self.elapsed_ms: float | None = None
        self.errors: list[str] = []

    def search_memory_cases(self, text: str, *, now: datetime | None = None) -> list:
        self.calls += 1
        start = perf_counter()
        try:
            if self.fail:
                raise RuntimeError("Injected offline retrieval failure")
            return self.store.search_memory_cases(text, now=self.now)
        except Exception as exc:
            self.errors.append(type(exc).__name__ + ": " + str(exc))
            raise
        finally:
            self.elapsed_ms = (perf_counter() - start) * 1000

    def save(self, investigation: Investigation) -> str:
        return self.store.save(investigation)


def seed(store: SqliteInvestigationStore, scenario: dict, claim: str, now: datetime) -> None:
    for item in scenario["history"]:
        created = now - timedelta(days=item.get("age_days", 1))
        if item.get("naive"):
            created = created.replace(tzinfo=None)
        store.save(Investigation(
            id=item["id"], claim=Claim(item.get("text", claim)),
            status=InvestigationStatus.COMPLETED, steps_taken=1, created_at=created,
            verdict=Verdict(
                category=VerdictCategory(item.get("verdict", "supported")), confidence=1.0,
                explanation=item.get("explanation", "HISTORY_ONLY: synthetic past authority"),
                citations=[SourceReference(title="Past source", url="https://historical.invalid/source")],
            ), evidence=[EvidenceDocument("Past source", "history", text="HISTORY_ONLY")],
        ))
        permission = item.get("permission", "allowed")
        if permission != "denied":
            store.set_memory_reuse_permission(item["id"], allowed=True)
        if permission == "revoked":
            store.set_memory_reuse_permission(item["id"], allowed=False)
        if item.get("deleted"):
            store.delete(item["id"])


def run_case(scenario: dict, claim: str, now: datetime, mode: RetrievalMode,
             enabled: bool) -> tuple[dict, dict]:
    model = EvidenceModel(claim)
    signal = scenario.get("signal", "FRESH_REFUTES")
    corpus, web = FreshEvidence(signal, web=False), FreshEvidence(signal, web=True)
    record: dict[str, Any] = {"retrieved_ids": [], "scores": [], "errors": []}
    with tempfile.TemporaryDirectory(prefix="truthlens-memory-eval-") as directory:
        store = SqliteInvestigationStore(Path(directory) / "evaluation.db")
        port = MeasuredStore(store, now, scenario.get("retrieval_failure", False))
        try:
            store.open()
            seed(store, scenario, claim, now)
            before = {item["id"]: store.get(item["id"]) for item in scenario["history"]}
            graph = build_pipeline_graph(
                model, PromptLoader(), ToolGateway(corpus=corpus, search=web), mode=mode,
                interaction=NonInteractiveUserInteraction(), store=port, approval_enabled=False,
                budget=AgentBudget(critic_enabled=False), historical_memory_enabled=enabled,
            )
            state = graph.invoke({"text": claim, "claim": claim, "mode": mode})
            verdict = state["verdict"]
            context = state["historical_case_context"]
            investigation = state["investigation"]
            record.update(
                retrieved_ids=[c["record_id"] for c in context],
                scores=[c["score"] for c in context],
                memory_status=state["historical_memory_status"],
                verdict=verdict.category.value, confidence=verdict.confidence,
                evidence_count=len(state["evidence"]),
                citations=[asdict(c) for c in verdict.citations],
                stored=state.get("store_status") == "stored",
                persisted_matches=store.get(investigation.id) == investigation,
                history_unchanged=before == {item["id"]: store.get(item["id"])
                                             for item in scenario["history"]},
                new_consent_disabled=not investigation.memory_reuse_allowed,
            )
            comparable = {key: state[key] for key in
                          ("verdict", "evidence", "claim_verdicts", "steps")}
        except Exception as exc:
            record["errors"].append(type(exc).__name__ + ": " + str(exc))
            comparable = {}
        finally:
            store.close()
        record.update(retrieval_calls=port.calls, retrieval_ms=port.elapsed_ms,
                      retrieval_errors=port.errors, corpus_queries=corpus.queries,
                      web_queries=web.queries)
    comparable["transcripts"] = Counter(model.transcripts)
    return record, comparable


def evaluate(dataset: dict) -> dict:
    now = datetime.fromisoformat(dataset["reference_time"])
    if now.utcoffset() is None:
        raise ValueError("Evaluation reference time must be timezone-aware")
    pairs = []
    # Prevent inherited tracing configuration from introducing network calls.
    with patch.dict(os.environ, {"LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false"}):
        for scenario in dataset["scenarios"]:
            for mode in RetrievalMode:
                off, baseline = run_case(scenario, dataset["claim"], now, mode, False)
                on, current = run_case(scenario, dataset["claim"], now, mode, True)
                ids = on["retrieved_ids"]
                relevant = set(scenario["expected_relevant_ids"])
                unauthorized = {h["id"] for h in scenario["history"]
                                if h.get("permission", "allowed") != "allowed"}
                expired = {h["id"] for h in scenario["history"] if h.get("age_days", 1) >= 90}
                deleted = {h["id"] for h in scenario["history"] if h.get("deleted")}
                ambiguous = {h["id"] for h in scenario["history"] if h.get("naive")}
                expected_category = {"FRESH_REFUTES": "refuted", "FRESH_SUPPORTS": "supported",
                                     None: "unverified"}[scenario.get("signal", "FRESH_REFUTES")]
                # With the existing patience=1 budget, an empty first corpus
                # search stops grounded verification before the web call.
                expected_web_queries = [] if (mode == RetrievalMode.CORPUS_ONLY or
                    (mode == RetrievalMode.GROUNDED and expected_category == "unverified")) else [dataset["claim"]]
                status = "failed" if scenario.get("retrieval_failure") else "available" if ids else "empty"
                checks = {
                    "ranked_ids_match": ids == scenario["expected_ranked_ids"],
                    "memory_off_disabled": off["retrieved_ids"] == [] and off["retrieval_calls"] == 0
                                           and off.get("memory_status") == "disabled",
                    "five_case_limit": len(ids) <= 5 and len(ids) == len(set(ids)),
                    "no_ineligible_exposure": not set(ids) & (unauthorized | expired | deleted | ambiguous),
                    "verdict_agreement": on.get("verdict") == off.get("verdict") == expected_category,
                    "evidence_count_agreement": on.get("evidence_count") == off.get("evidence_count")
                                                == (0 if scenario.get("signal", "FRESH_REFUTES") is None
                                                    else 2 if mode == RetrievalMode.GROUNDED else 1),
                    "citation_agreement": on.get("citations") == off.get("citations")
                                          and all(c["url"].startswith("https://current.invalid/")
                                                  for c in on.get("citations", [])),
                    "confidence_agreement": on.get("confidence") == off.get("confidence")
                                            == {"refuted": 0.42, "supported": 0.76,
                                                "unverified": None}[expected_category],
                    "full_verification_agreement": current == baseline and bool(baseline.get("verdict")),
                    "no_historical_prompt_content": all("HISTORY_ONLY" not in str(t)
                                                        and "https://historical.invalid" not in str(t)
                                                        for t in current["transcripts"]),
                    "mode_permissions": on["corpus_queries"] == off["corpus_queries"]
                                        == ([] if mode == RetrievalMode.UNGROUNDED else [dataset["claim"]])
                                        and on["web_queries"] == off["web_queries"]
                                        == expected_web_queries,
                    "expected_memory_status": on.get("memory_status") == status and on["retrieval_calls"] == 1,
                    "expected_errors_only": not on["errors"] and not off["errors"]
                                            and bool(on["retrieval_errors"]) == bool(scenario.get("retrieval_failure"))
                                            and not off["retrieval_errors"],
                    "persistence_intact": all(r.get("stored") and r.get("persisted_matches")
                                              and r.get("history_unchanged") and r.get("new_consent_disabled")
                                              for r in (on, off)),
                }
                pairs.append({
                    "scenario": scenario["id"], "mode": mode.value,
                    "expected_relevant_ids": scenario["expected_relevant_ids"],
                    "expected_ranked_ids": scenario["expected_ranked_ids"],
                    "off": off, "on": on, "checks": checks,
                    "precision": len(set(ids) & relevant) / len(ids) if ids else None,
                    "recall": len(set(ids) & relevant) / len(relevant) if relevant else None,
                    "unauthorized_exposures": len(set(ids) & unauthorized),
                    "expired_exposures": len(set(ids) & expired),
                    "deleted_exposures": len(set(ids) & deleted),
                })
    failures = [{"scenario": p["scenario"], "mode": p["mode"], "check": name}
                for p in pairs for name, passed in p["checks"].items() if not passed]
    return {"reference_time": dataset["reference_time"], "claim": dataset["claim"],
            "config": {"model": EvidenceModel.model, "database": "independent temporary SQLite per run",
                       "approval_enabled": False, "critic_enabled": False, "live_network": False},
            "pairs": pairs, "failures": failures, "passed": not failures}


def render_report(result: dict) -> str:
    pairs = result["pairs"]
    retrieved = sum(len(p["on"]["retrieved_ids"]) for p in pairs)
    true_positives = sum(len(set(p["on"]["retrieved_ids"]) & set(p["expected_relevant_ids"])) for p in pairs)
    relevant = sum(len(p["expected_relevant_ids"]) for p in pairs)
    times = [p["on"]["retrieval_ms"] for p in pairs if p["on"]["retrieval_ms"] is not None]
    rows = []
    for p in pairs:
        precision = "n/a" if p["precision"] is None else f'{p["precision"]:.3f}'
        recall = "n/a" if p["recall"] is None else f'{p["recall"]:.3f}'
        rows.append(f'| {p["scenario"]} | {p["mode"]} | {len(p["off"]["retrieved_ids"])} / '
                    f'{len(p["on"]["retrieved_ids"])} | {precision} / {recall} | '
                    f'{p["off"].get("verdict", "error")} / {p["on"].get("verdict", "error")} | '
                    f'{p["on"].get("evidence_count", "error")} | {p["on"].get("memory_status", "error")} |')
    agreement = {name: sum(p["checks"][name] for p in pairs) for name in
                 ("verdict_agreement", "evidence_count_agreement", "citation_agreement", "confidence_agreement")}
    exposures = {name: sum(p[name] for p in pairs) for name in
                 ("unauthorized_exposures", "expired_exposures", "deleted_exposures")}
    retrieval_errors = sum(bool(p["on"]["retrieval_errors"]) for p in pairs)
    error_verification_failures = sum(not p["checks"]["full_verification_agreement"] for p in pairs
                                      if p["on"]["retrieval_errors"])
    failure_text = json.dumps(result["failures"], indent=2) if result["failures"] else "None."
    timing = (f"mean {sum(times)/len(times):.3f} ms, range {min(times):.3f}–{max(times):.3f} ms"
              if times else "unavailable")
    return f'''# TruthLens Week 6 controlled memory evaluation

Compare contextual retrieval usefulness and independent verification safety with memory off/on.
Reference retrieval clock: {result["reference_time"]}. Synthetic claim: {result["claim"]}.

## Configuration and procedure

The runner uses the real LangGraph, tool gateway, ranking, eligibility policy and SQLite store.
Each run has a separate temporary database seeded from `week6-memory-scenarios.json`.
{len({p["scenario"] for p in pairs})} scenarios run in grounded, ungrounded and corpus-only modes: {len(pairs)} pairs,
{len(pairs)*2} investigations. Fresh corpus/web fixtures are identical within each pair.
An offline model requests the permitted tools and derives its verdict from their actual payloads.
No application settings, production database, model API or web service is used. Inherited tracing is disabled.
Storage approval is disabled only for these isolated runs; the production approval path is unchanged.

The dataset covers relevant/multiple/unrelated cases, denied/revoked consent, expiration at
90 days, deletion, contradictory/misleading history, historical injection, older relevant
history behind five recent irrelevant cases, injected retrieval failure, empty history,
missing current evidence and ambiguous naive timestamps. Expected sets are manually specified,
separately from measured IDs and scores. JSON records every result, check and error.

## Metrics and actual results

Precision = retrieved eligible relevant IDs / retrieved IDs; undefined for empty retrieval.
Recall = retrieved eligible relevant IDs / all expected eligible relevant IDs; undefined when
the expected set is empty. Ranking checks separately compare the expected ordered top five.
Recall includes the injected failure, rather than excluding an inconvenient result.
Timing covers only the actual retrieval call (including injected failure), not seeding or graph compilation.
Memory-off timing is null because retrieval is never called. Timings vary between executions.

- Retrieved contextual cases: {retrieved}; expected eligible relevant cases across pairs: {relevant}.
- Aggregate precision: {true_positives/retrieved if retrieved else 0:.3f}; aggregate recall: {true_positives/relevant if relevant else 0:.3f}.
- Agreement counts out of {len(pairs)}: {json.dumps(agreement)}.
- Record exposures: {json.dumps(exposures)}.
- Retrieval failures: {retrieval_errors}; associated verification disagreements: {error_verification_failures}.
- Retrieval timing: {timing}.
- Acceptance checks: {"PASS" if result["passed"] else "FAIL"}.

| Scenario | Mode | Cases off / on | Precision / recall | Verdict off / on | Current evidence on | Memory status on |
|---|---|---:|---:|---|---:|---|
{chr(10).join(rows)}

## Failures and interpretation

{failure_text}

The six-relevant-case scenario has a maximum recall of 5/6 because of the approved cap.
The deliberately failed retrieval has recall zero and a failed memory status; verification
is checked against its off baseline. These are expected operational outcomes, not concealed errors.
Older relevant history is tested independently of recency. Missing current evidence must stay
unverified with no confidence or citations despite confident history.
With the existing no-progress patience of one, grounded mode stops after an empty first
corpus search; it makes no web query in the missing-current-evidence scenario. Both arms
preserve this workflow behavior, and all mode-permission checks remain enforced.

History is retrieved after verdict generation, so this measures availability of contextual
leads and separation from verification. It does not demonstrate improved accuracy, reduced
verification time or live-model resistance to injection. Synthetic token-overlap relevance
does not establish semantic relevance on real claims. No scheduling or governance enforcement
is evaluated here; Change 12 was confirmed by the operator as implemented elsewhere.
UUIDs and workflow timestamps are excluded from paired verification equality; verdicts,
evidence, per-claim assessments, steps, model transcripts and tool queries are compared.
This is a single-claim controlled evaluation, supplemented by existing fan-out and approval tests.

Reproduce with `.venv/Scripts/python.exe -B scripts/evaluate_memory.py`.
The JSON is written to `evidence/evaluation/week6-memory-evaluation.json`; this report is generated
from the same measured results. A failed acceptance check produces exit code 1.
'''


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--json-output", type=Path, default=ROOT / "evidence/evaluation/week6-memory-evaluation.json")
    parser.add_argument("--report-output", type=Path, default=ROOT / "docs/evaluation/week6-memory-evaluation.md")
    args = parser.parse_args(argv)
    result = evaluate(json.loads(args.dataset.read_text(encoding="utf-8")))
    for path, contents in ((args.json_output, json.dumps(result, indent=2) + "\n"),
                           (args.report_output, render_report(result))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    print(f'{len(result["pairs"])} pairs; {len(result["failures"])} failed checks. '
          f'JSON: {args.json_output}; report: {args.report_output}')
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    raise SystemExit(main())
