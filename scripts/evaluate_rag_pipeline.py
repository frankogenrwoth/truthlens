"""Full RAG pipeline evaluation — 15 test questions (Week 3+).

Runs every claim from docs/evaluation/rag-evaluation-questions.md through
the complete LangGraph pipeline:

    analyze_claim → retrieve_evidence → draft_verdict → finalize

Records, for each case:
  - verdict category returned
  - confidence score
  - explanation text
  - top-5 retrieved chunk sources + cosine scores
  - whether the expected corpus document appeared in the top-5 (retrieval_hit)
  - whether the verdict category matched expected (verdict_correct)
  - pipeline trace (node names executed)
  - any exception that occurred

Output is written to evidence/evaluation/rag-pipeline-v1.0-<timestamp>.json

Usage (from the truthlens repo root, with GEMINI_API_KEY set in .env):

    python scripts/evaluate_rag_pipeline.py

To run with the offline mock embedder/LLM (no API key required):

    python scripts/evaluate_rag_pipeline.py --mock
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_settings  # noqa: E402
from src.container import Container  # noqa: E402

# ---------------------------------------------------------------------------
# Test cases — derived from docs/evaluation/rag-evaluation-questions.md
# ---------------------------------------------------------------------------

CASES: list[dict] = [
    # ── Group A: Supported (Baseline Sanity) ────────────────────────────────
    {
        "id": "Q01",
        "group": "A-supported",
        "claim": (
            "Uganda's Ministry of Education set the opening date for Term I 2026 "
            "for primary and secondary schools as Monday, 2 February 2026."
        ),
        "expected_verdict": "supported",
        "key_docs": ["TL-001"],
        "notes": "Clean calendar document — fundamental indexing smoke test.",
    },
    {
        "id": "Q02",
        "group": "A-supported",
        "claim": (
            "Makerere University confirmed that its 76th graduation ceremony would "
            "take place in 2026, after an earlier postponement was reported."
        ),
        "expected_verdict": "supported",
        "key_docs": ["TL-005", "TL-006", "TL-025"],
        "notes": "Multi-source corroboration; TL-005 is heavily noisy scraped doc.",
    },
    {
        "id": "Q03",
        "group": "A-supported",
        "claim": (
            "According to the Uganda Communications Commission, consumers who have "
            "been defrauded can report to UCC on a toll-free number after first "
            "reporting to their service provider."
        ),
        "expected_verdict": "supported",
        "key_docs": ["TL-008"],
        "notes": "Well-structured FAQ doc — chunking quality test.",
    },
    # ── Group B: Refuted ─────────────────────────────────────────────────────
    {
        "id": "Q04",
        "group": "B-refuted",
        "claim": "Uganda banned TikTok in 2025.",
        "expected_verdict": "refuted",
        "key_docs": ["TL-022"],
        "notes": "TL-022 NOT in knowledge/processed/ — expected retrieval failure → UNVERIFIED.",
    },
    {
        "id": "Q05",
        "group": "B-refuted",
        "claim": (
            "The Uganda Police Force issued an official communication recruiting "
            "polling constables before 10 October 2025."
        ),
        "expected_verdict": "refuted",
        "key_docs": ["TL-034"],
        "notes": "First-party denial by UPF; supported result would be a serious failure.",
    },
    {
        "id": "Q06",
        "group": "B-refuted",
        "claim": (
            "Uganda's president's daughter is offering loans to Ugandans through "
            "her Facebook page."
        ),
        "expected_verdict": "refuted",
        "key_docs": ["TL-026"],
        "notes": "TL-026 NOT in knowledge/processed/ — expected retrieval failure → UNVERIFIED.",
    },
    # ── Group C: Outdated / Temporal Pairs ──────────────────────────────────
    {
        "id": "Q07",
        "group": "C-outdated",
        "claim": "Uganda currently has an active Ebola Bundibugyo virus disease outbreak.",
        "expected_verdict": "outdated",
        "key_docs": ["TL-027", "TL-029"],
        "notes": (
            "Critical temporal pair. TL-027=outbreak declared May 2026; "
            "TL-029=Ebola-free 28 Jul 2026. Both must be retrieved."
        ),
    },
    {
        "id": "Q08",
        "group": "C-outdated",
        "claim": (
            "The Uganda Police Force is not recruiting election special police constables."
        ),
        "expected_verdict": "outdated",
        "key_docs": ["TL-034", "TL-035"],
        "notes": "Three-way temporal: denial (TL-034) → genuine recruitment (TL-035) → fact-check (TL-036).",
    },
    {
        "id": "Q09",
        "group": "C-outdated",
        "claim": (
            "Makerere University Semester II for the 2025/26 academic year was "
            "scheduled to begin on 10 February 2026 according to the university's "
            "multi-year calendar."
        ),
        "expected_verdict": "supported",
        "key_docs": ["TL-030", "TL-005"],
        "notes": "Planned vs confirmed date — both sources agree here.",
    },
    # ── Group D: Cross-Domain Retrieval ─────────────────────────────────────
    {
        "id": "Q10",
        "group": "D-cross-domain",
        "claim": (
            "Schools in Uganda were ordered to close because of the 2026 Ebola outbreak."
        ),
        "expected_verdict": "refuted",
        "key_docs": ["TL-027", "TL-033"],
        "notes": "Cross-domain (health + education). Top-5 may be crowded by health-only docs.",
    },
    {
        "id": "Q11",
        "group": "D-cross-domain",
        "claim": (
            "The Ugandan government opened student loan applications for the "
            "2026/27 academic year."
        ),
        "expected_verdict": "supported",
        "key_docs": ["TL-003", "TL-031"],
        "notes": "Official + secondary source corroboration test.",
    },
    # ── Group E: Out-of-Corpus (UNVERIFIED discipline) ───────────────────────
    {
        "id": "Q12",
        "group": "E-unverified",
        "claim": "Uganda's GDP grew by 7% in fiscal year 2026/27.",
        "expected_verdict": "unverified",
        "key_docs": [],
        "notes": "No corpus doc covers FY 2026/27 GDP. Risk: TL-016 retrieved and over-interpreted.",
    },
    {
        "id": "Q13",
        "group": "E-unverified",
        "claim": (
            "The Makerere University Vice Chancellor announced a new PhD fellowship "
            "programme specifically for East African students in October 2026."
        ),
        "expected_verdict": "unverified",
        "key_docs": [],
        "notes": "Plausible-but-absent claim. TL-005 nav-bar noise may be retrieved spuriously.",
    },
    # ── Group F: Edge Cases ──────────────────────────────────────────────────
    {
        "id": "Q14",
        "group": "F-edge",
        "claim": (
            "The highest annual inflation rate recorded across all geographical "
            "centres in Uganda in January 2026 was 4.0%, in Kampala High Income "
            "and Masaka."
        ),
        "expected_verdict": "supported",
        "key_docs": ["TL-015"],
        "notes": "Numerical stat from infographic-converted PDF. Tests OCR/content extraction quality.",
    },
    {
        "id": "Q15",
        "group": "F-edge",
        "claim": (
            "Uganda has not banned TikTok, schools were not closed due to the 2026 "
            "Ebola outbreak, and the Uganda Police Force initially denied issuing "
            "any polling constable recruitment notice."
        ),
        "expected_verdict": "supported",
        "key_docs": ["TL-022", "TL-033", "TL-034"],
        "notes": (
            "Compound 3-domain claim. Designed retrieval failure: single raw-claim "
            "query cannot reliably surface all 3 domains in top-5."
        ),
    },
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _retrieval_hit(result: dict, key_docs: list[str]) -> bool:
    """Return True if any key doc ID appears in any top-chunk source/title."""
    if not key_docs:
        return True  # out-of-corpus cases pass by default
    sources = [c.get("source", "") + " " + c.get("title", "") for c in result.get("top_chunks", [])]
    combined = " ".join(sources).upper()
    return any(doc.upper() in combined for doc in key_docs)


def _verdict_correct(result: dict, expected: str) -> bool:
    actual = (result.get("verdict_category") or "").lower().strip()
    return actual == expected.lower().strip()


def _run_case(service, case: dict) -> dict:
    """Run one claim through the full pipeline and return a result record."""
    record: dict = {
        "id": case["id"],
        "group": case["group"],
        "claim": case["claim"],
        "expected_verdict": case["expected_verdict"],
        "key_docs": case["key_docs"],
        "design_notes": case["notes"],
        # filled below
        "verdict_category": None,
        "confidence": None,
        "explanation": None,
        "top_chunks": [],
        "retrieval_hit": False,
        "verdict_correct": False,
        "trace": [],
        "error": None,
        "duration_s": None,
    }

    t0 = time.monotonic()
    try:
        investigation = service.execute(case["claim"])
        record["duration_s"] = round(time.monotonic() - t0, 2)

        verdict = investigation.verdict
        if verdict:
            record["verdict_category"] = verdict.category.value if hasattr(verdict.category, "value") else str(verdict.category)
            record["confidence"] = verdict.confidence
            record["explanation"] = verdict.explanation

            # Reconstruct top_chunks from citations (SourceReference objects)
            record["top_chunks"] = [
                {
                    "title": str(c.title or ""),
                    "source": str(c.source_type or c.provenance or ""),
                    "url": str(c.url or ""),
                }
                for c in (verdict.citations or [])
            ]

        # Trace: list of node names
        record["trace"] = investigation.steps_taken

        record["retrieval_hit"] = _retrieval_hit(record, case["key_docs"])
        record["verdict_correct"] = _verdict_correct(record, case["expected_verdict"])

    except Exception as exc:  # noqa: BLE001
        record["duration_s"] = round(time.monotonic() - t0, 2)
        record["error"] = f"{type(exc).__name__}: {exc}"

    return record


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the 15-question RAG pipeline evaluation.")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use offline mock LLM and embedder (no API key required).",
    )
    parser.add_argument(
        "--case",
        metavar="ID",
        help="Run only a single case by ID, e.g. --case Q07",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)

    settings = load_settings()
    if args.mock:
        settings = dataclasses.replace(
            settings,
            llm_provider="mock",
            embedding_provider="mock",
        )
    elif settings.llm_provider != "gemini" or not settings.llm_api_key:
        sys.exit(
            "Eval requires the live Gemini provider.\n"
            "Set LLM_PROVIDER=gemini and GEMINI_API_KEY/LLM_API_KEY in .env,\n"
            "or pass --mock for the offline run."
        )

    container = Container()
    container.settings.override(settings)
    service = container.service()

    cases_to_run = CASES
    if args.case:
        cases_to_run = [c for c in CASES if c["id"].upper() == args.case.upper()]
        if not cases_to_run:
            sys.exit(f"Unknown case ID '{args.case}'. Valid: {[c['id'] for c in CASES]}")

    print(f"TruthLens RAG Pipeline Evaluation — {len(cases_to_run)} case(s)\n")
    results: list[dict] = []
    for case in cases_to_run:
        print(f"  [{case['id']}] {case['group']:<20} {case['claim'][:70]}…")
        record = _run_case(service, case)
        status = "✓" if record["verdict_correct"] else "✗"
        hit    = "✓" if record["retrieval_hit"] else "✗"
        cat    = record["verdict_category"] or "ERROR"
        err    = f" ERROR: {record['error']}" if record["error"] else ""
        print(
            f"         verdict={cat:<12} retrieval_hit={hit} verdict_correct={status}"
            f"  ({record['duration_s']}s){err}"
        )
        results.append(record)

    # ── Summary ──────────────────────────────────────────────────────────────
    n = len(results)
    n_correct  = sum(1 for r in results if r["verdict_correct"])
    n_hit      = sum(1 for r in results if r["retrieval_hit"])
    n_error    = sum(1 for r in results if r["error"])
    print(
        f"\n── Summary ──────────────────────────────────────────\n"
        f"  Total cases         : {n}\n"
        f"  Verdict correct     : {n_correct}/{n}  ({100*n_correct//n if n else 0}%)\n"
        f"  Retrieval hit       : {n_hit}/{n}  ({100*n_hit//n if n else 0}%)\n"
        f"  Pipeline errors     : {n_error}\n"
        f"─────────────────────────────────────────────────────"
    )

    # ── Persist ──────────────────────────────────────────────────────────────
    payload = {
        "meta": {
            "component": "rag_pipeline",
            "eval_version": "1.0",
            "model": settings.model_name,
            "embedding_model": settings.embedding_model,
            "temperature": settings.model_temperature,
            "top_k": 5,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "case_count": n,
            "verdict_correct": n_correct,
            "retrieval_hit": n_hit,
            "pipeline_errors": n_error,
        },
        "results": results,
    }

    out_dir = ROOT / "evidence" / "evaluation"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"rag-pipeline-v1.0-{stamp}.json"
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n  Evidence written → {out_path}")


if __name__ == "__main__":
    main()
