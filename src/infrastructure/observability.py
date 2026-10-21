"""Structured observability logging for TruthLens pipeline runs.

Provides four log channels — one per Task 28 subtask:

  - model call logging   : prompt, response, latency, token hint
  - retrieval logging    : query, result count, top document scores
  - tool call logging    : tool name, arguments, outcome, latency
  - agent trace logging  : full decision loop with node-level timestamps

Every function emits a single structured JSON line to the named logger at
INFO level, so the output can be consumed by any log aggregator (stdout,
file, CloudWatch, etc.) without code changes.

Usage — call each function at the point the event occurs:

    from src.infrastructure.observability import (
        log_model_call,
        log_retrieval,
        log_tool_call,
        log_agent_trace,
    )

No framework imports — this module is plain Python so it can be imported
by pipeline nodes, adapters, or tests without pulling in LangGraph.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

# ── Named loggers — one per channel ─────────────────────────────────────────

_MODEL_LOGGER     = logging.getLogger("truthlens.model")
_RETRIEVAL_LOGGER = logging.getLogger("truthlens.retrieval")
_TOOL_LOGGER      = logging.getLogger("truthlens.tool")
_TRACE_LOGGER     = logging.getLogger("truthlens.trace")


def _emit(logger: logging.Logger, payload: dict[str, Any]) -> None:
    """Serialise `payload` as a single JSON line and emit at INFO."""
    logger.info(json.dumps(payload, default=str, ensure_ascii=False))


# ── 1. Model call logging ────────────────────────────────────────────────────

def log_model_call(
    *,
    run_id: str,
    node: str,
    model: str,
    prompt_chars: int,
    response_chars: int,
    latency_ms: float,
    structured: bool = False,
    error: str | None = None,
) -> None:
    """Log one LLM call: node, model, sizes, latency, and any error.

    Called by every node that calls `llm.complete_text` or
    `llm.complete_structured`.

    Args:
        run_id:         The investigation id for the current run.
        node:           Pipeline node name (e.g. ``"analyze_claim"``).
        model:          Model identifier (e.g. ``"gemini-3.5-flash-lite"``).
        prompt_chars:   Total character count of all messages sent.
        response_chars: Character count of the model's reply.
        latency_ms:     Wall-clock time from request to response in ms.
        structured:     True when JSON mode / structured output was used.
        error:          Exception message if the call failed, else None.
    """
    _emit(_MODEL_LOGGER, {
        "event":          "model_call",
        "run_id":         run_id,
        "node":           node,
        "model":          model,
        "prompt_chars":   prompt_chars,
        "response_chars": response_chars,
        "latency_ms":     round(latency_ms, 1),
        "structured":     structured,
        "error":          error,
    })


# ── 2. Retrieval logging ─────────────────────────────────────────────────────

def log_retrieval(
    *,
    run_id: str,
    source: str,
    query: str,
    result_count: int,
    top_scores: list[float],
    latency_ms: float,
    error: str | None = None,
) -> None:
    """Log one retrieval call: source, query, result count, scores, latency.

    Called by ``retrieve_evidence`` (corpus) and ``web_search`` (Tavily)
    nodes after each search completes.

    Args:
        run_id:       The investigation id for the current run.
        source:       ``"corpus"`` or ``"web_search"``.
        query:        The query string sent to the retriever.
        result_count: Number of results returned.
        top_scores:   Cosine / relevance scores for the top-k results.
        latency_ms:   Wall-clock retrieval time in ms.
        error:        Exception message if retrieval failed, else None.
    """
    _emit(_RETRIEVAL_LOGGER, {
        "event":        "retrieval",
        "run_id":       run_id,
        "source":       source,
        "query":        query[:120],          # truncate long claims
        "result_count": result_count,
        "top_scores":   [round(s, 4) for s in top_scores[:5]],
        "latency_ms":   round(latency_ms, 1),
        "error":        error,
    })


# ── 3. Tool call logging ─────────────────────────────────────────────────────

def log_tool_call(
    *,
    run_id: str,
    tool_name: str,
    call_id: str,
    arguments: dict[str, Any],
    ok: bool,
    result_summary: str,
    latency_ms: float,
    error: str | None = None,
) -> None:
    """Log one tool invocation: name, arguments, outcome, latency.

    Called inside the agent loop in ``analyze_claim`` after every tool
    call is answered.

    Args:
        run_id:         The investigation id for the current run.
        tool_name:      Tool name (``"query_corpus"``, ``"query_web"``,
                        ``"critic"``).
        call_id:        Provider correlation handle (from ``ToolCall.id``).
        arguments:      Raw argument dict the model sent.
        ok:             True if the tool returned a usable result.
        result_summary: Short human-readable description of the result.
        latency_ms:     Wall-clock time for the tool call in ms.
        error:          Error message if ``ok`` is False, else None.
    """
    _emit(_TOOL_LOGGER, {
        "event":          "tool_call",
        "run_id":         run_id,
        "tool_name":      tool_name,
        "call_id":        call_id,
        "arguments":      arguments,
        "ok":             ok,
        "result_summary": result_summary[:200],
        "latency_ms":     round(latency_ms, 1),
        "error":          error,
    })


# ── 4. Agent trace logging ───────────────────────────────────────────────────

def log_agent_trace(
    *,
    run_id: str,
    claim_id: str,
    node: str,
    step: int,
    iteration: int | None = None,
    stop_reason: str | None = None,
    verdict_category: str | None = None,
    tool_calls_this_turn: int = 0,
    corpus_calls_used: int = 0,
    web_calls_used: int = 0,
    elapsed_ms: float | None = None,
) -> None:
    """Log one agent decision-loop event with timing and budget state.

    Called at the start and end of each iteration inside
    ``build_analyze_claim_node`` and at each node boundary in the graph.

    Args:
        run_id:               The investigation id for the current run.
        claim_id:             Sub-claim id being investigated.
        node:                 Node name (e.g. ``"analyze_claim"``).
        step:                 Pipeline step counter.
        iteration:            Agent loop iteration index (None for non-agent nodes).
        stop_reason:          Why the loop stopped (``"verdict_ready"``,
                              ``"tool_call_budget"``, ``"no_progress"``, etc.).
        verdict_category:     Verdict emitted this turn if any.
        tool_calls_this_turn: Number of tool calls made in this iteration.
        corpus_calls_used:    Cumulative corpus budget used so far.
        web_calls_used:       Cumulative web search budget used so far.
        elapsed_ms:           Wall-clock time since node entry in ms.
    """
    _emit(_TRACE_LOGGER, {
        "event":                "agent_trace",
        "run_id":               run_id,
        "claim_id":             claim_id,
        "node":                 node,
        "step":                 step,
        "iteration":            iteration,
        "stop_reason":          stop_reason,
        "verdict_category":     verdict_category,
        "tool_calls_this_turn": tool_calls_this_turn,
        "corpus_calls_used":    corpus_calls_used,
        "web_calls_used":       web_calls_used,
        "elapsed_ms":           round(elapsed_ms, 1) if elapsed_ms else None,
    })


# ── Convenience: configure logging to stdout ─────────────────────────────────

def configure_logging(level: int = logging.INFO) -> None:
    """Point all TruthLens loggers at stdout with JSON lines.

    Call once at application startup (``src/main.py``) or in a test
    fixture. Idempotent — safe to call multiple times.
    """
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    for name in (
        "truthlens.model",
        "truthlens.retrieval",
        "truthlens.tool",
        "truthlens.trace",
    ):
        logger = logging.getLogger(name)
        if not logger.handlers:
            logger.addHandler(handler)
        logger.setLevel(level)


# ── Simple latency helper ────────────────────────────────────────────────────

class Timer:
    """Context manager that measures elapsed wall-clock time in ms.

    Usage::

        with Timer() as t:
            result = some_call()
        log_model_call(..., latency_ms=t.elapsed_ms)
    """

    def __enter__(self) -> Timer:
        self._start = time.monotonic()
        return self

    def __exit__(self, *_: Any) -> None:
        self.elapsed_ms = (time.monotonic() - self._start) * 1000

    @property
    def elapsed_ms(self) -> float:
        return getattr(self, "_elapsed_ms", 0.0)

    @elapsed_ms.setter
    def elapsed_ms(self, value: float) -> None:
        self._elapsed_ms = value
