# TruthLens — Tool Catalogue and Tool/API Schemas

**Module:** BSE4104 — Emerging Trends in Software Engineering
**Week:** 4 — Tools and Function Calling
**Component:** `src/infrastructure/tool_gateway.py` (`ToolGateway`)
**Status:** Implemented and tested for two retrieval tools and one side-effecting tool

---

## 1. Purpose and Scope

TruthLens is a bounded fact-checking agent. It does not answer from model memory alone; it
retrieves grounding evidence through an explicit, permission-gated tool layer before a verdict
is drafted.

This catalogue documents the tools that **currently exist in the system**. It is deliberately
limited to implemented, testable behaviour. Tools that are planned but not yet built are listed
separately in §6 so that the boundary between what works and what is intended stays explicit.

### Design principles applied to every tool

| Principle | How it is enforced |
|---|---|
| **Explicit contract** | Every tool declares typed inputs and outputs in this document and is implemented behind a port interface (`src/application/interfaces.py`). |
| **Permission is not the model's choice** | Retrieval mode is set by the application, not chosen by the LLM. `ToolPermissions.for_mode()` is the single source of truth (`src/domain/permissions.py:24`). |
| **Fail closed on authorization** | An unauthorized call raises `PermissionError` and the underlying provider is never invoked. |
| **Fail open on availability, fail closed on authority** | A provider outage degrades to empty evidence so the pipeline continues; a permission denial is never swallowed. |
| **Human approval before side effects** | A side-effecting tool asks the operator through `require_approval` (`src/infrastructure/approval.py`) and is skipped if consent is refused. |
| **Traceable provenance** | Every returned evidence item carries source metadata so the verdict can be grounded and cited. |

---

## 2. Tool Inventory

| # | Config name | Method | Category | Side effect | Authorization |
|---|---|---|---|---|---|
| T1 | `search_web` | `ToolGateway.execute_web_search` | Retrieval — open web | None (read-only) | `web_search` permission |
| T2 | `query_corpus` | `ToolGateway.execute_corpus_search` | Retrieval — controlled corpus | None (read-only) | `corpus_search` permission |
| T3 | `store_document` | `InvestigationStore.save` via the `store_document` node | Persistence | **Writes a row to SQLite** | Human approval gate |

Tool names in `Settings.allowed_tools` (`src/config.py:55`) are `["search_web", "query_corpus"]`.

Both retrieval tools are invoked through a single choke point, `ToolGateway`, which re-checks
permission at call time. The pipeline additionally omits unauthorized tools from the graph, so an
unauthorized capability is absent twice: at wiring time and at call time (defense in depth).

T3 is dispatched from the pipeline's final node rather than through `ToolGateway`, because it is
not a retrieval tool and carries no `RetrievalMode` permission — it is gated on *consent* instead
(§3, T3).

---

## 3. Tool Contracts

### T1 — `search_web` (open web search)

**Purpose.** Retrieve external grounding evidence for a claim from the public web, together with a
short synthesized answer that is stored for the verdict step.

**Backing implementation.** `TavilySearchClient` (`src/infrastructure/search_client.py:13`) against
the Tavily search API. An offline `MockSearchClient` is used when no API key is configured, so the
pipeline remains runnable and testable offline.

**Authorization.** Requires `permissions.web_search == True`. Derived from the run's
`RetrievalMode` by the application. The gateway raises `PermissionError` before any provider call
if the permission is absent (`src/infrastructure/tool_gateway.py:33`).

**Side effects.** None. Read-only. No state is written, and no user-supplied content is executed.

#### Input schema

| Field | Type | Required | Default | Constraints |
|---|---|---|---|---|
| `query` | string | Yes | — | Must be a non-empty string after stripping; otherwise `ValueError` |
| `search_depth` | string | No | `"advanced"` | Passed through to the provider (`"basic"` / `"advanced"`) |
| `max_results` | integer | No | `5` | Upper bound on returned hits |
| `include_answer` | boolean \| string | No | `"basic"` | Provider flag controlling the synthesized answer |

```json
{
  "type": "object",
  "required": ["query"],
  "properties": {
    "query": { "type": "string", "minLength": 1 },
    "search_depth": { "type": "string", "enum": ["basic", "advanced"], "default": "advanced" },
    "max_results": { "type": "integer", "minimum": 1, "default": 5 },
    "include_answer": { "type": ["boolean", "string"], "default": "basic" }
  },
  "additionalProperties": false
}
```

#### Output schema

```json
{
  "type": "object",
  "required": ["query", "results"],
  "properties": {
    "query": { "type": "string" },
    "answer": { "type": ["string", "null"] },
    "results": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["title", "url"],
        "properties": {
          "title": { "type": "string" },
          "url": { "type": "string", "format": "uri" },
          "content": { "type": "string" },
          "score": { "type": "number" },
          "published_date": { "type": ["string", "null"] },
          "favicon": { "type": ["string", "null"] },
          "result_id": { "type": ["string", "null"] }
        }
      }
    },
    "response_time": { "type": ["number", "null"] },
    "request_id": { "type": ["string", "null"] }
  }
}
```

Implemented as the `WebSearchResponse` / `WebSearchResult` domain types
(`src/domain/models.py:113` and `src/domain/models.py:126`).

#### Failure behaviour

| Condition | Behaviour |
|---|---|
| Mode does not permit web search | `PermissionError` raised; provider never called |
| Empty or whitespace query | `ValueError` |
| API key missing at client construction | `ValueError` at startup, not at call time |
| Provider timeout, HTTP error, malformed payload | Non-fatal. The pipeline catches the error and substitutes an empty `WebSearchResponse`, so a live-search outage degrades the run to corpus-only evidence rather than aborting it |
| Result item missing `url` | Silently dropped during mapping; cannot be cited, so it is not usable as evidence |

**Deliberate distinction:** a permission denial is re-raised untouched, while a transport failure is
absorbed. Authority is never traded away for availability
(`src/infrastructure/pipeline/nodes.py:148`).

---

### T2 — `query_corpus` (controlled corpus search)

**Purpose.** Retrieve grounding evidence from the team's controlled, versioned corpus of Ugandan
legislation, so that verdicts are anchored to approved sources rather than open-web opinion.

**Backing implementation.** `EmbeddingCorpusRetriever`
(`src/infrastructure/vector_corpus.py:31`) over the SQLite embedding store written by the Week 3
indexing pipeline. The query is embedded with the same embedder used at index time and chunks are
ranked by cosine similarity.

**Authorization.** Requires `permissions.corpus_search == True`. Raises `PermissionError` before
the store is opened if the permission is absent
(`src/infrastructure/tool_gateway.py:51`).

**Side effects.** None at query time. The tool opens the store read-only and closes it in a
`finally` block.

#### Input schema

| Field | Type | Required | Default | Constraints |
|---|---|---|---|---|
| `query` | string | Yes | — | Non-empty after stripping; empty query returns `[]` rather than raising |
| `top_k` | integer | No | `5` | Clamped to a minimum of 1 |

```json
{
  "type": "object",
  "required": ["query"],
  "properties": {
    "query": { "type": "string", "minLength": 1 },
    "top_k": { "type": "integer", "minimum": 1, "default": 5 }
  },
  "additionalProperties": false
}
```

#### Output schema

A ranked list of chunk records, ordered by descending similarity. Each record maps 1:1 onto the
`EvidenceDocument` domain type (`src/domain/models.py:100`).

```json
{
  "type": "array",
  "maxItems": 5,
  "items": {
    "type": "object",
    "required": ["title", "source", "text", "score"],
    "properties": {
      "title": { "type": "string" },
      "source": { "type": "string" },
      "url": { "type": ["string", "null"] },
      "text": { "type": "string" },
      "score": { "type": "number", "minimum": 0, "maximum": 1 },
      "metadata": { "type": "object", "additionalProperties": { "type": "string" } }
    }
  }
}
```

`score` is cosine similarity in `[0, 1]`. `metadata` carries the source document's parsed header
(`source_id`, `title`, `org`, `url`, `tier`, `area`, `role`), which is what makes the result
citable.

#### Failure behaviour

| Condition | Behaviour |
|---|---|
| Mode does not permit corpus search | `PermissionError` raised; store never opened |
| Empty or whitespace query | Returns `[]` — no evidence, no error |
| Embedding database file missing | Returns `[]` |
| Store present but contains no chunks | Returns `[]` |
| **Index/embedder drift** — stored `model` or `dimensions` differ from the active embedder | Returns `[]` rather than scoring against a mismatched vector space |
| Provider unavailable | Not applicable; retrieval is local |

This tool never raises for a retrieval problem. It returns an empty evidence set, which the
downstream verdict step handles by declining to assert a verdict. The drift guard is the important
one: it is the same model-and-dimension check the indexer enforces on writes, so a re-index with a
different embedding model can never silently corrupt retrieval.

### T3 — `store_document` (persist the investigation)

**Purpose.** Persist the finished `Investigation` — claim, analysis, verdict and evidence — so the
run can be retrieved later. This is the pipeline's only write.

**Backing implementation.** `SqliteInvestigationStore` (`src/infrastructure/investigation_store.py`)
against `Settings.sqlite_path` (`DATABASE_URL`, default `data/truthlens.db`). The schema is created
on open, so a fresh checkout needs no migration.

**Authorization.** None by `RetrievalMode` — the tool is permitted in every mode. What it requires
instead is **consent**: `require_approval` (`src/infrastructure/approval.py`) puts a yes/no
permission question through the `UserInteractionPort` before the write.

**Side effects.** Writes one row to `investigations`. Re-saving the same `record_id` upserts rather
than duplicating, so an updated run replaces its earlier snapshot.

#### Approval behaviour

| Situation | Prompted? | Result |
|---|---|---|
| CLI run, `TOOL_APPROVAL_REQUIRED=true`, operator answers yes | Yes | Row written; `store_status="stored"` |
| CLI run, operator answers no | Yes | No write; `store_status="declined"`; the verdict is still returned |
| CLI run, answer cannot be parsed | Yes | Re-asked with the parse error, up to `max_attempts` (default 3), then **declined** |
| Any non-interactive run (HTTP API, piped stdin, CI) | No | Assumed approved; `store_status="stored"`, `store_auto_approved=true` |
| `TOOL_APPROVAL_REQUIRED=false` | No | Gate bypassed entirely |
| No `InvestigationStore` wired | No | Node is not registered in the graph at all |

Asking suspends the graph with LangGraph's `interrupt()`, so the run pauses at this node and
resumes from a checkpoint once an answer arrives. A refusal is not an error: `store_document`
records the outcome in state and the run continues, so declining a save never discards a
completed analysis.

The question's `default` is `true` so that unattended runs are never blocked by a permission
gate. That default is applied **only** when nobody was available to ask. A prompt an operator
never actually answered — retries exhausted, or stdin at EOF — resolves to a refusal, so a typo
or a dead terminal cannot approve a write. A bare Enter is a deliberate answer and does take
the default.

#### Failure behaviour

| Condition | Behaviour |
|---|---|
| Operator refuses | `store_status="declined"`; nothing written |
| Answer unparseable `max_attempts` times | `store_status="declined"`; never resolved from the default |
| Operator disappears mid-prompt (stdin EOF) | `store_status="declined"`; never resolved from the default |
| Database unreachable or write fails | `store_status="failed"`; the exception is not propagated, so the verdict survives |
| No investigation in state (should not happen) | `store_status="skipped"` |

#### Output schema

`summarize` — the state keys this node writes:

| Field | Type | Meaning |
|---|---|---|
| `store_status` | string | `stored` \| `declined` \| `failed` \| `skipped` |
| `store_record_id` | string \| null | Primary key written; `null` unless `stored` |
| `store_auto_approved` | boolean | `true` when nobody was asked and the default was assumed |

---

## 4. Authorization Matrix

Retrieval mode is chosen by the application at request time. Permissions are derived, never
inferred by the model.

| `RetrievalMode` | `web_search` (T1) | `corpus_search` (T2) | Effective toolset |
|---|---|---|---|
| `GROUNDED` | Granted | Granted | T1 + T2 |
| `UNGROUNDED` | Granted | **Denied** | T1 |
| `CORPUS_ONLY` | **Denied** | Granted | T2 |

The graph is compiled per mode, so denied tools are never registered as nodes
(`src/infrastructure/pipeline/graph.py:55`), and the gateway independently refuses the call. Both
controls are covered by tests.

---

## 5. Orchestration

Tools are dispatched from fixed pipeline nodes rather than selected freely by the model. The
compiled graph is mode-specific and linear:

```
GROUNDED      analyze_claim -> retrieve_evidence (T2) -> web_search (T1) -> draft_verdict -> finalize -> store_document (T3)
UNGROUNDED    analyze_claim ->                web_search (T1) -> draft_verdict -> finalize -> store_document (T3)
CORPUS_ONLY   analyze_claim -> retrieve_evidence (T2) ->               draft_verdict -> finalize -> store_document (T3)
```

Every mode ends `finalize -> store_document (T3)`, so the run closes with an approved write.

Every tool call is recorded in the run trace with the step name, and the step counter increments
per tool invocation, so steps taken is auditable per run.

---

## 6. Known Gaps (not yet implemented)

Recorded honestly so the current boundary is unambiguous:

| Gap | Status |
|---|---|
| **Low-risk side-effecting tool** (e.g. create a draft investigation record) | **Implemented** — T3 `store_document` writes the finished investigation to SQLite. |
| **Human approval gate** before a higher-impact action | **Implemented** — `require_approval` gates T3; interactive runs are asked, unattended runs are assumed approved. |
| **API-mediated approval** (an HTTP client answering out of band) | **Not implemented.** Only console interaction exists; an API run never suspends, it auto-approves. |
| **Durable checkpoints for paused runs** | **Not implemented.** The checkpointer is in-memory, so a paused run does not survive a process restart. |
| **Approval before retrieval** (rather than only before writes) | **Not implemented.** Retrieval is read-only and still authorized purely by `RetrievalMode`. |
| **Model-driven tool selection** | **Not implemented.** The model does not emit tool calls; the pipeline decides which tools run. Tools are wired per mode, not chosen per step. |
| **Declared `allowed_tools` config not enforced in code** | The `Settings.allowed_tools` list (`src/config.py:55`) is documentation of intent. Runtime authorization is derived from `RetrievalMode` via `ToolPermissions`, which is the enforced path. |
| **Schema-level input validation** | Inputs are validated in code (non-empty query, clamped `top_k`, URL presence) rather than by a declarative schema validator. |

---

## 7. Test Evidence

`tests/unit/test_investigation_modes.py` — 8 tests, plus 1 in `test_web_search_node.py`. **9 tests,
all passing** (verified via `python -m unittest tests.unit.test_investigation_modes
tests.unit.test_web_search_node`).

**Authorization (denial):**
- `test_denies_web_in_corpus_only` — T1 denied under `CORPUS_ONLY`; asserts the provider was never called.
- `test_denies_corpus_in_ungrounded` — T2 denied under `UNGROUNDED`; asserts the retriever was never called.
- `test_allows_both_in_grounded` — both tools execute exactly once when permitted.

**Permission derivation:**
- `test_permissions_matrix` — the full 3×2 mode-to-permission mapping.
- `test_context_derives_permissions` — permissions derive from the execution context's mode.

**Tool wiring per mode (end-to-end):**
- `test_grounded_uses_corpus_and_web` — both sources present in resulting evidence.
- `test_ungrounded_skips_corpus` — corpus retriever call count is 0; all evidence is `web_search`.
- `test_corpus_only_skips_web` — search call count is 0; no `web_search` evidence.

**Provider failure handling:**
- `tests/unit/test_web_search_node.py::test_appends_web_hits_to_corpus_evidence` — web hits are
  appended to existing corpus evidence rather than replacing it.

**Human approval gate (`tests/unit/test_store_document_approval.py`, 16 tests):**
- `test_asks_a_yes_no_permission_question_naming_the_tool` — the gate builds a `YES_NO` question naming the tool.
- `test_refusal_is_reported_as_not_approved` / `test_failure_to_ask_refuses_rather_than_writing` — a refusal, and an interaction layer that cannot ask, both deny.
- `test_interactive_run_asks_before_writing` — end to end: the graph suspends, the operator answers `n`, no row is written, and the verdict is still returned.
- `test_interactive_run_saves_when_approved` — the same run with `y` writes the row.
- `test_interactive_run_reprompts_an_unparseable_answer` — `maybe` then `y` produces two prompts; the second carries the parse error and `attempt: 2`.
- `test_non_interactive_run_saves_without_asking` — an unattended run never suspends and is assumed approved.
- `test_no_store_configured_skips_the_node_entirely` — with no store wired, no prompt is ever issued.
- `test_storage_failure_is_recorded_not_raised` — a failing write yields `store_status="failed"`, not an exception.

**Question framework (`tests/unit/test_user_interaction.py`, 29 tests):**
- Parser tables for all three kinds — accepted spellings, index/value matching for `CHOICE`, out-of-range and unknown-word rejection, `required` text handling, and blank-falling-back-to-default.
- `test_first_invoke_suspends_with_the_question` / `test_invalid_answer_reprompts_with_the_error` / `test_valid_answer_resumes_and_completes` — the suspend → reject → re-suspend → accept cycle over a real compiled graph.
- `test_exhausted_retries_refuse_rather_than_take_the_default` — after `max_attempts` the gate declines; a retry loop must never fall through to a fail-open default.
- `test_operator_who_never_answers_cannot_get_a_write_through` — end to end: a console session with no operator still asks, and writes nothing.

**Persistence (`tests/unit/test_investigation_store.py`, 11 tests):**
- `test_round_trips_the_full_investigation` — claim, mode, analysis, verdict, citations and evidence all survive a write/read cycle.
- `test_resaving_the_same_id_upserts_instead_of_duplicating` — re-saving updates rather than appends.
- `test_data_survives_reopening_the_database`, `test_partial_investigation_round_trips`.
- `test_open_is_optional_the_store_opens_itself_on_first_use` — a DI singleton must work without an explicit `open()` by the caller.
- `test_reopening_after_close_works`, `test_close_is_idempotent`.

The two denial tests assert on the *provider call count* as well as the raised exception. This
matters: it proves the call was blocked *before* reaching the external service, not merely caught
afterwards.

## Failure-mode testing

The failure cases above are exercised systematically in
[`docs/testing/tool-test-plan.md`](../testing/tool-test-plan.md): normal invocation, missing
params, unauthorized requests, unavailable services, unexpected provider responses, and the
human approval flow — with expected outputs per category. It also records three confirmed
gaps in Tavily response validation (non-numeric `score`, non-dict result entries,
non-numeric `response_time`) that currently cost a run its web evidence silently.
