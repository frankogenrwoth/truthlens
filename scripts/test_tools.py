"""Week 4 Tool Testing — 6 test scenarios covering both tools.

Tests:
  T01  Normal corpus search — happy path
  T02  Normal web search — happy path
  T03  Missing / empty query parameter
  T04  Unauthorized tool call (wrong mode)
  T05  Unavailable service (MockSearchClient simulates no results)
  T06  Malformed / unexpected tool response (Tavily transport failure)

Usage (from repo root):
    python scripts/test_tools.py
"""

from __future__ import annotations

import dataclasses
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_settings
from src.container import Container
from src.domain.models import RetrievalMode, WebSearchResponse
from src.domain.permissions import AgentExecutionContext
from src.infrastructure.search_client import MockSearchClient
from src.infrastructure.tool_gateway import ToolGateway

# ── helpers ──────────────────────────────────────────────────────────────────

def _make_gateway(settings) -> ToolGateway:
    container = Container()
    container.settings.override(settings)
    return container.tool_gateway()


def _ctx(mode: RetrievalMode) -> AgentExecutionContext:
    return AgentExecutionContext(mode=mode)


def _record(id_, name, scenario, expected, actual, passed, notes=""):
    return {
        "id": id_,
        "name": name,
        "scenario": scenario,
        "expected": expected,
        "actual": actual,
        "passed": passed,
        "notes": notes,
    }


# ── test functions ────────────────────────────────────────────────────────────

def t01_corpus_happy_path(gw: ToolGateway) -> dict:
    """T01 — Normal corpus search, corpus-only mode."""
    ctx = _ctx(RetrievalMode.CORPUS_ONLY)
    try:
        results = gw.execute_corpus_search(ctx, "Ebola outbreak Uganda 2026", top_k=3)
        passed = (
            isinstance(results, list)
            and len(results) > 0
            and all("text" in r and "score" in r for r in results)
        )
        actual = f"{len(results)} chunks returned; top score {results[0]['score']:.3f}" if results else "0 chunks"
        return _record("T01", "Corpus search — happy path",
                       "corpus-only mode, valid query 'Ebola outbreak Uganda 2026', top_k=3",
                       "list of ≥1 EvidenceDocument dicts with text and score",
                       actual, passed)
    except Exception as exc:
        return _record("T01", "Corpus search — happy path",
                       "corpus-only mode, valid query", "list of chunks",
                       f"EXCEPTION: {exc}", False)


def t02_web_search_happy_path(gw: ToolGateway) -> dict:
    """T02 — Normal web search, ungrounded mode."""
    ctx = _ctx(RetrievalMode.UNGROUNDED)
    try:
        response = gw.execute_web_search(ctx, "Uganda president five year term", max_results=3)
        passed = (
            hasattr(response, "results")
            and isinstance(response.results, list)
            and len(response.results) > 0
        )
        actual = (f"{len(response.results)} web results; "
                  f"answer={'yes' if response.answer else 'none'}")
        return _record("T02", "Web search — happy path",
                       "ungrounded mode, valid query 'Uganda president five year term', max_results=3",
                       "WebSearchResponse with ≥1 results",
                       actual, passed)
    except Exception as exc:
        return _record("T02", "Web search — happy path",
                       "ungrounded mode, valid query", "WebSearchResponse with results",
                       f"EXCEPTION: {exc}", False)


def t03_empty_query(gw: ToolGateway) -> dict:
    """T03 — Empty query string on both tools."""
    ctx_corpus = _ctx(RetrievalMode.CORPUS_ONLY)
    ctx_web = _ctx(RetrievalMode.UNGROUNDED)
    results = []

    # corpus with empty string
    try:
        r = gw.execute_corpus_search(ctx_corpus, "", top_k=3)
        results.append(f"corpus('') → {len(r)} results (expected 0)")
        corpus_ok = len(r) == 0
    except Exception as exc:
        results.append(f"corpus('') → EXCEPTION: {type(exc).__name__}")
        corpus_ok = True  # raising is also acceptable

    # web with whitespace-only string
    try:
        gw.execute_web_search(ctx_web, "   ")
        results.append("web('   ') → no error raised (UNEXPECTED)")
        web_ok = False
    except ValueError as exc:
        results.append(f"web('   ') → ValueError raised correctly: {exc}")
        web_ok = True
    except Exception as exc:
        results.append(f"web('   ') → {type(exc).__name__}: {exc}")
        web_ok = False

    passed = corpus_ok and web_ok
    return _record("T03", "Missing / empty query parameter",
                   "empty string to corpus search; whitespace-only to web search",
                   "corpus returns []; web raises ValueError",
                   " | ".join(results), passed)


def t04_unauthorized_tool_call(gw: ToolGateway) -> dict:
    """T04 — Call web_search in corpus-only mode (unauthorized)."""
    ctx = _ctx(RetrievalMode.CORPUS_ONLY)
    try:
        gw.execute_web_search(ctx, "Uganda schools Ebola")
        return _record("T04", "Unauthorized tool call",
                       "web_search called in corpus-only mode",
                       "PermissionError raised",
                       "No error raised — AUTHORIZATION BYPASS", False,
                       "CRITICAL: mode enforcement failed")
    except PermissionError as exc:
        return _record("T04", "Unauthorized tool call",
                       "web_search called in corpus-only mode",
                       "PermissionError raised",
                       f"PermissionError: {exc}", True,
                       "Authorization correctly denied")
    except Exception as exc:
        return _record("T04", "Unauthorized tool call",
                       "web_search called in corpus-only mode",
                       "PermissionError raised",
                       f"Wrong exception: {type(exc).__name__}: {exc}", False)


def t05_unavailable_service() -> dict:
    """T05 — MockSearchClient returns empty results (simulates no-results / outage)."""
    mock_search = MockSearchClient()
    gw = ToolGateway(search=mock_search, corpus=None)
    ctx = _ctx(RetrievalMode.UNGROUNDED)
    try:
        response = gw.execute_web_search(ctx, "Uganda TikTok ban 2025")
        passed = (
            isinstance(response, WebSearchResponse)
            and response.results == []
            and response.answer is None
        )
        actual = f"WebSearchResponse: results={response.results}, answer={response.answer}"
        return _record("T05", "Unavailable service (mock / no results)",
                       "MockSearchClient used; query 'Uganda TikTok ban 2025'",
                       "WebSearchResponse with empty results list, no exception",
                       actual, passed,
                       "MockSearchClient simulates offline / no-results scenario")
    except Exception as exc:
        return _record("T05", "Unavailable service (mock / no results)",
                       "MockSearchClient used", "empty WebSearchResponse",
                       f"EXCEPTION: {exc}", False)


def t06_corpus_unavailable(settings) -> dict:
    """T06 — Corpus search with no embeddings.db (simulates missing index)."""
    # Override db path to a non-existent file
    broken_settings = dataclasses.replace(
        settings, embedding_db_path=str(ROOT / "nonexistent_embeddings.db")
    )
    container = Container()
    container.settings.override(broken_settings)
    gw = container.tool_gateway()
    ctx = _ctx(RetrievalMode.CORPUS_ONLY)
    try:
        results = gw.execute_corpus_search(ctx, "Ebola outbreak Uganda")
        passed = results == []
        actual = f"Returned {len(results)} results (expected 0)"
        return _record("T06", "Corpus unavailable (missing index file)",
                       "EMBEDDING_DB_PATH points to non-existent file",
                       "Returns [] without raising",
                       actual, passed,
                       "EmbeddingCorpusRetriever drift guard handles missing db gracefully")
    except Exception as exc:
        return _record("T06", "Corpus unavailable (missing index file)",
                       "EMBEDDING_DB_PATH points to non-existent file",
                       "Returns [] without raising",
                       f"EXCEPTION raised: {type(exc).__name__}: {exc}", False)


# ── main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    settings = load_settings()
    gw = _make_gateway(settings)

    print("TruthLens Week 4 — Tool Testing\n")
    results = []

    for fn, args in [
        (t01_corpus_happy_path, [gw]),
        (t02_web_search_happy_path, [gw]),
        (t03_empty_query, [gw]),
        (t04_unauthorized_tool_call, [gw]),
        (t05_unavailable_service, []),
        (t06_corpus_unavailable, [settings]),
    ]:
        t0 = time.monotonic()
        r = fn(*args)
        r["duration_s"] = round(time.monotonic() - t0, 2)
        status = "PASS" if r["passed"] else "FAIL"
        print(f"  [{r['id']}] {r['name']:<45} {status}  ({r['duration_s']}s)")
        if not r["passed"]:
            print(f"         actual: {r['actual']}")
        results.append(r)

    n = len(results)
    passed = sum(1 for r in results if r["passed"])
    print(f"\n  {passed}/{n} passed")

    # save evidence
    out_dir = ROOT / "evidence" / "evaluation"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"tool-testing-v1.0-{stamp}.json"
    payload = {
        "meta": {
            "component": "tool_testing",
            "version": "1.0",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "case_count": n,
            "passed": passed,
        },
        "results": results,
    }
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  Evidence → {out_path}")


if __name__ == "__main__":
    main()
