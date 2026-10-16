# Week 7 Observability & Logging — TruthLens

**Deliverable:** Observability & Logging (Task 28)
**Date:** 2026-10-01
**Owner:** Dorcus (QA/Security Lead)
**Implementation:** `src/infrastructure/observability.py`
**Sample trace:** `evidence/traces/sample-observability-trace-20261001.jsonl`

---

## Overview

TruthLens emits structured JSON log lines across four named logging
channels. Each channel covers one category of observable event in the
pipeline. All output is newline-delimited JSON (JSONL) so logs can be
piped into any aggregator (stdout, file, CloudWatch, Datadog) without
code changes.

| Channel | Logger name | Task |
|---|---|---|
| Model call logging | `truthlens.model` | 28.1 |
| Retrieval logging | `truthlens.retrieval` | 28.2 |
| Tool call logging | `truthlens.tool` | 28.3 |
| Agent trace logging | `truthlens.trace` | 28.4 |

**Source file:** `src/infrastructure/observability.py`

---

## 1. Model Call Logging

**Function:** `log_model_call()`
**Logger:** `truthlens.model`

Logs every LLM call — prompt size, response size, latency, whether
structured output mode was used, and any error.

**Fields:**

| Field | Type | Description |
|---|---|---|
| `event` | str | Always `"model_call"` |
| `run_id` | str | Investigation id |
| `node` | str | Pipeline node that made the call |
| `model` | str | Model identifier (e.g. `gemini-3.5-flash-lite`) |
| `prompt_chars` | int | Total characters in all messages sent |
| `response_chars` | int | Characters in the model's reply |
| `latency_ms` | float | Wall-clock time from request to response |
| `structured` | bool | True if JSON mode was used |
| `error` | str\|null | Exception message if call failed |

**Example log line:**
```json
{"event": "model_call", "run_id": "46b09b9c", "node": "extract_claims",
 "model": "gemini-3.5-flash-lite", "prompt_chars": 312,
 "response_chars": 148, "latency_ms": 3838.2, "structured": true,
 "error": null}
```

---

## 2. Retrieval Logging

**Function:** `log_retrieval()`
**Logger:** `truthlens.retrieval`

Logs every retrieval call — source (corpus or web), query string,
number of results, top cosine/relevance scores, and latency.

**Fields:**

| Field | Type | Description |
|---|---|---|
| `event` | str | Always `"retrieval"` |
| `run_id` | str | Investigation id |
| `source` | str | `"corpus"` or `"web_search"` |
| `query` | str | Query string (truncated to 120 chars) |
| `result_count` | int | Number of results returned |
| `top_scores` | list[float] | Top-5 cosine/relevance scores |
| `latency_ms` | float | Wall-clock retrieval time |
| `error` | str\|null | Exception message if retrieval failed |

**Example log line:**
```json
{"event": "retrieval", "run_id": "46b09b9c", "source": "corpus",
 "query": "The President of Uganda is elected for a five-year term.",
 "result_count": 5, "top_scores": [0.8798, 0.8297, 0.8111, 0.8107, 0.7899],
 "latency_ms": 10180.3, "error": null}
```

---

## 3. Tool Call Logging

**Function:** `log_tool_call()`
**Logger:** `truthlens.tool`

Logs every tool invocation — tool name, arguments, outcome (ok/error),
result summary, and latency. Called inside the agent loop after each
tool call is answered.

**Fields:**

| Field | Type | Description |
|---|---|---|
| `event` | str | Always `"tool_call"` |
| `run_id` | str | Investigation id |
| `tool_name` | str | `"query_corpus"`, `"query_web"`, or `"critic"` |
| `call_id` | str | Provider correlation handle |
| `arguments` | dict | Raw argument dict the model sent |
| `ok` | bool | True if tool returned a usable result |
| `result_summary` | str | Short description of the result (≤200 chars) |
| `latency_ms` | float | Wall-clock time for the tool call |
| `error` | str\|null | Error message if ok is False |

**Example log line:**
```json
{"event": "tool_call", "run_id": "46b09b9c", "tool_name": "query_corpus",
 "call_id": "call_abc123",
 "arguments": {"query": "The President of Uganda...", "top_k": 5},
 "ok": true,
 "result_summary": "5 chunks from TL-021 Constitution of Uganda, top score 0.8798",
 "latency_ms": 10180.3, "error": null}
```

---

## 4. Agent Trace Logging

**Function:** `log_agent_trace()`
**Logger:** `truthlens.trace`

Logs each step in the agent decision loop — node name, iteration,
stop reason, verdict produced, tool budget consumed, and elapsed time.
Provides a complete audit trail of every agent decision.

**Fields:**

| Field | Type | Description |
|---|---|---|
| `event` | str | Always `"agent_trace"` |
| `run_id` | str | Investigation id |
| `claim_id` | str | Sub-claim id being investigated |
| `node` | str | Pipeline node name |
| `step` | int | Pipeline step counter |
| `iteration` | int\|null | Agent loop iteration (null for non-agent nodes) |
| `stop_reason` | str\|null | Why loop stopped (`"verdict_ready"`, `"tool_call_budget"`, etc.) |
| `verdict_category` | str\|null | Verdict emitted this turn if any |
| `tool_calls_this_turn` | int | Tool calls in this iteration |
| `corpus_calls_used` | int | Cumulative corpus budget used |
| `web_calls_used` | int | Cumulative web search budget used |
| `elapsed_ms` | float\|null | Wall-clock time since node entry |

**Example log line:**
```json
{"event": "agent_trace", "run_id": "46b09b9c", "claim_id": "c1",
 "node": "analyze_claim", "step": 3, "iteration": 2,
 "stop_reason": "verdict_ready", "verdict_category": "supported",
 "tool_calls_this_turn": 1, "corpus_calls_used": 1, "web_calls_used": 0,
 "elapsed_ms": 19493.4}
```

---

## 5. Sample Trace Output

**File:** `evidence/traces/sample-observability-trace-20261001.jsonl`

A real 11-line JSONL trace from running the pipeline on claim:
*"The President of Uganda is elected for a five-year term."*
in `corpus-only` mode.

The trace shows the full sequence:
1. `text_evidence` node entry (2.1ms)
2. `extract_claims` node — model call, 3838ms, structured=true
3. `analyze_claim` iteration 1 — model thinking turn (4102ms)
4. `query_corpus` tool call — 5 chunks from TL-021, top score 0.8798 (10180ms)
5. Retrieval log — 5 results, scores [0.8798, 0.8297, 0.8111, 0.8107, 0.7899]
6. `analyze_claim` iteration 2 — verdict model call (5210ms)
7. Agent trace — stop_reason=`"verdict_ready"`, verdict=`"supported"`
8. `combine_verdicts` node (1.2ms)
9. `save_verdict` node — completed (2.8ms)

Total pipeline time: ~23 seconds for a corpus-only run.

---

## How to Enable Logging

Call `configure_logging()` once at startup:

```python
from src.infrastructure.observability import configure_logging
configure_logging()  # emits JSON lines to stdout
```

Or configure individual loggers in your logging config:

```python
import logging
logging.getLogger("truthlens.model").setLevel(logging.INFO)
logging.getLogger("truthlens.retrieval").setLevel(logging.INFO)
logging.getLogger("truthlens.tool").setLevel(logging.INFO)
logging.getLogger("truthlens.trace").setLevel(logging.INFO)
```

---

## Source File Index

| File | Role |
|---|---|
| `src/infrastructure/observability.py` | All 4 logging functions + Timer helper + configure_logging() |
| `evidence/traces/sample-observability-trace-20261001.jsonl` | Sample 11-line JSONL trace output |
| `src/infrastructure/pipeline/nodes.py` | Existing `_LOGGER` and `call_log` that observability extends |
