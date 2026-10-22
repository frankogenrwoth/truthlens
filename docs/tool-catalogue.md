# TruthLens Tool Catalogue

**Week:** 4 — Tools and Function Calling
**Date:** 2026-09-25
**Last revised:** with the tool-calling agent rewrite
**Owner:** AI Engineering Lead / QA Lead

The plain-language Week 4 overview is preserved in the
[historical catalogue](tools/archive/tool-catalogue-week4.md). This document
describes the current implementation.

---

## Overview

TruthLens exposes three tools to its per-claim agent: `query_corpus`,
`query_web`, and `critic`.

The model does not reach any provider directly. It emits a tool call, and the
agent loop (`analyze_claim` in
`src/infrastructure/pipeline/nodes.py`) dispatches it to a handler built by
`src/infrastructure/pipeline/agent_tools.py`. The two retrieval handlers go
through the `ToolGateway`
(`src/infrastructure/tool_gateway.py`), which enforces an authorization check
before every call.

**Every handler is total.** A tool that fails returns a readable error
payload the model can react to, instead of raising. A Tavily outage costs one
search, not the investigation. The one exception is `PermissionError`: a tool
dispatched outside its mode is a wiring bug, and it stays loud.

---

## Who Calls What, and When

Retrieval is no longer a fixed sequence of graph nodes. The pipeline splits a
submission into sub-claims, then runs one agent task per claim — and the model
decides which tool to call, with what query, and when to stop. So a tool's
"when it is called" is a decision by the model, bounded by the budget, not a
position in the graph.

The graph itself is now mode-independent:

```
text_evidence -> extract_claims -> analyze_claim (one task per claim, via Send)
              -> combine_verdicts -> save_verdict -> END
```

All three tools are registered once. What differs per mode is the *catalogue
each agent task is shown*, derived from the mode at task time.

---

## Tool Allow-List

Tool availability is determined by `RetrievalMode`, set by the caller at
request time. The model cannot change the mode.

| Mode | `query_corpus` | `query_web` | `critic` |
|---|---|---|---|
| `corpus-only` | ✅ Offered | ✗ Denied | ✅ Offered |
| `ungrounded` | ✗ Denied | ✅ Offered | ✅ Offered |
| `grounded` | ✅ Offered | ✅ Offered | ✅ Offered |

`critic` is offered in every mode. It inspects evidence the model already
holds and retrieves nothing, so mode permissions do not restrict it —
judging evidence is not retrieval.

`Settings.allowed_tools` (`ALLOWED_TOOLS`) can narrow this further, and can
only ever narrow: a name absent from the list is dropped, and a name in the
list that the mode denies is never added. The model cannot widen its own
access by asking for a different tool.

Authorization is enforced in two places (defense in depth):

1. **Catalogue level** — `build_tool_specs(permissions)` builds the tool list
   the model is offered, so a denied tool is never described to it. A call to
   it anyway is refused in the transcript with the reason recorded, and costs
   no budget, because it never reached a provider.
2. **Gateway level** — `ToolGateway.execute_corpus_search()` and
   `ToolGateway.execute_web_search()` raise `PermissionError` if the
   permission flag is `False`, even if a handler was somehow wired
   incorrectly.

Source: `src/domain/permissions.py`,
`src/infrastructure/pipeline/agent_tools.py`,
`src/infrastructure/tool_gateway.py`

---

## Tool 1 — query_corpus

### Purpose

Searches the TruthLens controlled knowledge corpus for document chunks
semantically relevant to a query. Returns ranked evidence grounded in
authoritative Ugandan government and fact-check documents. Preferred for
legal, constitutional and official claims.

### Input Schema

| Field | Type | Required | Description |
|---|---|---|---|
| `query` | `str` | Yes | A focused search query — not the whole claim |
| `top_k` | `int` | No (default: 5) | Maximum number of chunks to return |

### Output Schema

The model reads bounded JSON, one object per hit:

```json
{"hits": [{"title": "...", "source": "...", "url": null, "score": 0.91, "text": "..."}]}
```

Empty results return `{"hits": [], "note": "No relevant corpus documents found."}`
rather than an empty object, so "nothing found" is legible to the model as a
finding rather than as a broken tool. Per-hit text is truncated to keep one
search from crowding out the conversation.

The handler converts this into `EvidenceDocument` values on the claim's
verdict. Duplicates are dropped within a claim by `source` plus text prefix.

### Authorization

Requires `ToolPermissions.corpus_search == True`. Denied in `ungrounded` mode.

### Failure Behaviour

| Condition | Behaviour |
|---|---|
| Empty query string | Returns `{"error": "query_corpus needs a non-empty 'query'."}` |
| `embeddings.db` missing or drifted | Returns `[]` → an empty `hits` payload |
| Database read error | Returns `{"error": "query_corpus failed: ..."}`; the loop continues |
| Not in the catalogue for this mode | Refused in the transcript; no budget spent |
| `PermissionError` | Raised — a wiring bug, not a transport fault |

A per-tool budget (`MAX_CORPUS_QUERIES`) is checked before dispatch; a call
past it is refused and ends the loop with `stop_reason="tool_budget_exhausted"`.

### Implementation

- Dispatch: `build_tool_handlers()` in `src/infrastructure/pipeline/agent_tools.py`
- Payload rendering: `corpus_result()`
- Gateway method: `ToolGateway.execute_corpus_search()`
- Underlying port: `EmbeddingCorpusRetriever.search()`

---

## Tool 2 — query_web

### Purpose

Queries the open web via the Tavily Search API for live evidence beyond the
controlled corpus — a person's current age or office, a recent statistic, or
anything the corpus predates.

### Input Schema

| Field | Type | Required | Description |
|---|---|---|---|
| `query` | `str` | Yes | A focused search query — not the whole claim |
| `max_results` | `int` | No (default: 5) | Maximum web results to return |

The gateway itself additionally accepts `search_depth` and `include_answer`,
which the handler does not expose: the model has no business choosing Tavily
transport options, and it should not be able to ask for a deeper, more
expensive search than the run budget allows.

### Output Schema

```json
{"answer": "...", "results": [{"title": "...", "url": "...", "score": 0.82, "text": "..."}]}
```

Web hits reach a verdict with `source="web_search"`, so the API and CLI can
tell open-web evidence from controlled-corpus evidence. Per-result text is
truncated like corpus hits.

### Authorization

Requires `ToolPermissions.web_search == True`. Denied in `corpus-only` mode.

### Side Effects

An outbound network request to Tavily, and the only external call in the
system. Read-only: no records are written.

### Failure Behaviour

| Condition | Behaviour |
|---|---|
| Empty query string | Returns `{"error": "query_web needs a non-empty 'query'."}` |
| Invalid / expired API key | Returns `{"error": "query_web failed: ..."}`; the loop continues |
| Network timeout / Tavily unavailable | Same — a `{"error": ...}` payload the model can react to |
| Not in the catalogue for this mode | Refused in the transcript; no budget spent |
| `PermissionError` | Raised — a wiring bug, not a transport fault |

A per-tool budget (`MAX_SEARCH_QUERIES`) applies as for `query_corpus`.

### Implementation

- Dispatch: `build_tool_handlers()`
- Payload rendering: `web_result()`
- Gateway method: `ToolGateway.execute_web_search()`
- Underlying client: `TavilySearchClient` (live) / `MockSearchClient` (offline)

---

## Tool 3 — critic

### Purpose

Asks whether the evidence gathered so far actually settles the claim, and
reports what is still missing. It is a *reasoning* tool, not a retrieval one:
it inspects what the model has and returns a judgement.

### Input Schema

| Field | Type | Required | Description |
|---|---|---|---|
| `reasoning` | `str` | Yes | What the evidence so far shows |
| `claim` | `str` | Yes | The claim being verified |
| `evidence_summary` | `str` | No | The evidence, if the model is supplying it directly |

### Output Schema

```json
{"sufficient": false, "gaps": ["no date for the appointment"], "next_query_hint": "...", "confidence_in_evidence": 0.4}
```

### Advisory Only

**The critic cannot stop a run.** It shapes the model's behaviour — telling it
what is still missing — but every exit from the agent loop is a hard counter
this codebase checks, never a judgement the critic or the model supplies:

| `stop_reason` | Cause |
|---|---|
| `final_answer` | the model returned no tool calls |
| `iteration_budget` | `MAX_ITERATIONS` turns taken |
| `tool_call_budget` | `MAX_TOOL_CALLS` reached |
| `tool_budget_exhausted` | a per-tool budget reached |
| `no_progress` | `NO_PROGRESS_PATIENCE` turns of searching added no new evidence |
| `model_error` | the model could not be reached |

That separation is deliberate. A model that never consults the critic still
terminates correctly, and a critic that says "sufficient" cannot cut an
investigation short on a hunch.

The critic is also not counted as "searching": it yields no evidence by
design, so a turn spent consulting it does not advance the `no_progress`
counter. Otherwise one consultation would end the run and deny the model the
second opinion it asked for.

### Failure Behaviour

An unreachable critic fails **open on sufficiency** — it returns
`CRITIC_UNAVAILABLE`, whose `sufficient` is `False`. Reading an outage as
"the evidence is fine" would end every investigation early and confidently.

Set `CRITIC_ENABLED=false` to leave the tool out of the catalogue entirely.

### Implementation

- Dispatch: `build_tool_handlers()` → `run_critic`
- Judgement: `Critic.review()` in `src/infrastructure/pipeline/agent_tools.py`
- Prompt: `critic` in `prompts/prompts.yml`
- Backed by the injected `LLMPort` (a structured call), not by a provider

---

## Human Approval

The three tools above create no records and change nothing outside the run.
`query_web` has an external network side effect but is read-only.

Approval is required for the one write in the pipeline: `save_verdict`, which
persists the investigation through the `InvestigationStore`. It asks through
`UserInteractionPort` (`require_approval`), which suspends the graph with
LangGraph's `interrupt()` — so the run must be compiled with a checkpointer
and driven with a `thread_id`. A refusal is not a failure: the verdict is
returned and nothing is written.

Mode remains a human-controlled gate at request time. The model can neither
escalate its own permissions nor approve its own write.

---

## Budget Reference

Every tool call is bounded per claim by `AgentBudget`
(`src/config.py`), built from settings. Defaults are deliberately tight,
because the fan-out multiplies them: six claims at eight calls each is up to
~70 provider calls for one submission.

| Setting | Default | Bounds |
|---|---|---|
| `MAX_ITERATIONS` | 5 | model turns per claim |
| `MAX_TOOL_CALLS` | 8 | total tool calls per claim |
| `MAX_CORPUS_QUERIES` | 3 | `query_corpus` calls per claim |
| `MAX_SEARCH_QUERIES` | 3 | `query_web` calls per claim |
| `NO_PROGRESS_PATIENCE` | 1 | barren-search turns tolerated |
| `MAX_CLAIMS_PER_TEXT` | 6 | claims extracted before the rest are dropped |
| `MAX_INPUT_CHARS` | 20000 | input text cap; the rest is truncated |
| `CRITIC_ENABLED` | true | whether `critic` is offered |
| `ALLOWED_TOOLS` | all three | operator narrowing of the catalogue |

Whichever budget fires, the loop asks the model once more for an assessment
from the evidence already gathered. Running out of budget should yield a
shallow verdict, not none.

---

## Source File Index

| File | Role |
|---|---|
| `src/domain/permissions.py` | `ToolPermissions` — allow-list derived from mode |
| `src/domain/models.py` | `RetrievalMode`, `WebSearchResponse`, `EvidenceDocument`, `ClaimVerdict` |
| `src/application/agent.py` | `ToolSpec`, `ToolCall`, `ModelTurn` — the tool-call types |
| `src/infrastructure/llm_client.py` | `complete_with_tools` — native tool calls, with a plain-text fallback |
| `src/infrastructure/pipeline/agent_tools.py` | Tool specs, dispatch table, payloads, `Critic` |
| `src/infrastructure/tool_gateway.py` | `ToolGateway` — permission enforcement + delegation |
| `src/infrastructure/pipeline/nodes.py` | `analyze_claim` — the agent loop and its stop conditions |
| `src/infrastructure/pipeline/graph.py` | The graph, and the per-claim `Send` fan-out |
| `src/config.py` | `AgentBudget` — the bounds above |
| `prompts/prompts.yml` | `claim_agent`, `critic`, `claim_extractor`, `verdict_combiner` |
