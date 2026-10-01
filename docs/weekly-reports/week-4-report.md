# Week 4 Progress Report — TruthLens

**Group:** BSE4104 Capstone — TruthLens
**Week ending:** Thursday 25 September 2026
**Week:** Week 4 — Tools and Function Calling
**Submitted by:** Dorcus (QA/Security Lead)

---

## 1. Work completed against weekly objectives

| Deliverable | Status | Evidence |
|---|---|---|
| Tool Design — 2 tools defined with full contracts | **Done** | `docs/tool-catalogue.md` — purpose, input schema, output schema, authorization, failure behaviour for `query_corpus` and `web_search` |
| Tool Implementation — both tools wired to pipeline | **Done** | `src/infrastructure/tool_gateway.py`, `src/infrastructure/search_client.py`, `src/domain/permissions.py`, `src/infrastructure/pipeline/graph.py` |
| Tool allow-list enforced | **Done** | `ToolPermissions.for_mode()` in `src/domain/permissions.py`; `ToolGateway` raises `PermissionError` on unauthorized calls |
| Tool Testing — 6 scenarios, pass/fail table | **Done** | `scripts/test_tools.py`; `docs/evaluation/week4-tool-testing.md`; `evidence/evaluation/tool-testing-v1.0-20260930-234005.json` — 5/6 passed |
| Week 4 Progress Report | **Done** | This document |

---

## 2. Key engineering decisions and rationale

**Two tools, not one.**
The pipeline required two distinct retrieval capabilities: a controlled corpus
search (`query_corpus`) for authoritative grounded evidence, and a live web
search (`web_search`) for claims that the corpus cannot cover. Separating them
into distinct tools with distinct permission flags means each can be authorized
independently per retrieval mode.

**Mode-derived authorization, not per-call configuration.**
Rather than requiring the caller to declare which tools to allow on each
request, authorization is derived deterministically from the `RetrievalMode`
enum set at request time. The three modes (`corpus-only`, `ungrounded`,
`grounded`) map to a `ToolPermissions` dataclass via a single lookup table in
`src/domain/permissions.py`. The model cannot change the mode — it is set by
the caller before the pipeline runs.

**Defense in depth on tool authorization.**
Authorization is enforced in two places: the graph builder
(`build_pipeline_graph`) omits unauthorized tool nodes entirely, so they never
exist in the compiled LangGraph; and `ToolGateway` re-checks permissions at
call time and raises `PermissionError` if somehow called without authorization.
Both layers are needed — the graph-level guard prevents the node from running;
the gateway-level guard catches any future wiring mistakes.

**Graceful degradation over hard failure for web search.**
The `build_web_search_node` factory catches all non-permission transport
exceptions and returns an empty `WebSearchResponse` rather than aborting the
pipeline. A Tavily outage means the verdict is produced from corpus evidence
alone, not a 500 error to the caller.

**Tavily for web search.**
Selected because it provides structured search results (title, URL, content,
score, published date) in a single API call with an existing Python SDK. The
`include_answer` parameter gives the verdict generator a pre-synthesised web
summary in addition to raw results, reducing the evidence context length.

---

## 3. Tool contracts summary

### Tool 1 — query_corpus

| Field | Value |
|---|---|
| Purpose | Semantic search over the TruthLens controlled corpus |
| Input | `query: str`, `top_k: int = 5` |
| Output | `list[dict]` — chunks with `title`, `source`, `text`, `score`, `metadata` |
| Authorized in | `corpus-only`, `grounded` |
| Denied in | `ungrounded` — raises `PermissionError` |
| Side effects | None — read-only |
| Failure | Empty query → `[]`; missing db → `[]`; wrong mode → `PermissionError` |

### Tool 2 — web_search

| Field | Value |
|---|---|
| Purpose | Live open-web search via Tavily API |
| Input | `query: str`, `search_depth: str = "advanced"`, `max_results: int = 5`, `include_answer = "basic"` |
| Output | `WebSearchResponse` — `answer`, `results[]` with title/url/content/score |
| Authorized in | `ungrounded`, `grounded` |
| Denied in | `corpus-only` — raises `PermissionError` |
| Side effects | Outbound HTTPS request to `api.tavily.com` (read-only) |
| Failure | Empty query → `ValueError`; transport error → empty response, pipeline continues; wrong mode → `PermissionError` |

Full contracts including field-level schemas: `docs/tool-catalogue.md`.

---

## 4. Tool test results

**5/6 passed.** Runner: `scripts/test_tools.py`.

| ID | Test | Result |
|---|---|---|
| T01 | Corpus search — happy path | **PASS** — 3 chunks, top score 0.847 |
| T02 | Web search — happy path | **FAIL** — Windows SSL cert issue on dev machine |
| T03 | Empty / missing query parameter | **PASS** — corpus returns `[]`; web raises `ValueError` |
| T04 | Unauthorized tool call (wrong mode) | **PASS** — `PermissionError` raised correctly |
| T05 | Unavailable service (MockSearchClient) | **PASS** — empty response, no crash |
| T06 | Corpus unavailable (missing index file) | **PASS** — returns `[]` gracefully |

T02 failure is a **Windows SSL certificate store issue on this development
machine**, not a code or auth defect. The Tavily API key is valid and the
endpoint is reachable — confirmed by a direct `requests.post(..., verify=False)`
call which returned `HTTP 200` with 2 results. Web search has also been
confirmed working end-to-end in prior pipeline runs (see
`evidence/evaluation/rag-pipeline-v1.0-20260924-131926.json`, grounded-mode
cases returning 10 web results each).

---

## 5. Failures / challenges and response

**F1 — Windows SSL certificate verification failure (T02)**
`TavilySearchClient` uses the Python `requests`/`httpx` stack, which relies on
the Windows certificate store. An intermediate CA certificate is missing on the
development machine, causing `SSLCertVerificationError`.
*Response:* documented as a dev-environment issue; confirmed the API works
correctly; fix is to install the missing CA (`pip install certifi` or
Windows Update). Not blocking production.

**F2 — `web_search` transport failures are silently swallowed**
The `build_web_search_node` factory catches all non-permission exceptions.
This is correct for graceful degradation, but it means SSL or timeout errors
in production would not surface in logs.
*Response:* identified as a logging gap; a structured log call should be added
to the exception handler in a future sprint. Low risk for now as the verdict
generator will produce `unverified` if no evidence is returned, which is the
correct safe fallback.

**F3 — Duplicate paths in embeddings.db from previous indexing run**
TL-005 and TL-006 were indexed under both `education/` and
`processed/education/` paths, wasting retrieval slots with duplicate chunks.
*Response:* documented in the Week 3 evaluation; the indexer's hash-based
deduplication should prevent this if both paths resolve to the same file, but
the prior run predated that fix. Will be resolved when the corpus is
re-indexed in Week 5.

---

## 6. Evidence links

**GitHub (https://github.com/frankogenrwoth/truthlens):**
- `0cfe353` — Add retrieval modes with authorized corpus/web tool access
  (`tool_gateway.py`, `permissions.py`, `search_client.py`, updated pipeline nodes)
- `872d096` — Add interface and infrastructure to interact with the open web via Tavily
- `d327127` — feat(eval): Week 3 RAG evaluation (includes evaluation runner used for tool testing)

**New files this week:**
- `docs/tool-catalogue.md` — Tool Catalogue (Task 15.7)
- `scripts/test_tools.py` — Tool test runner (Task 17)
- `docs/evaluation/week4-tool-testing.md` — Test results table (Task 17.7)
- `evidence/evaluation/tool-testing-v1.0-20260930-234005.json` — Raw test evidence

**ClickUp:** Week 4 tasks — Tool Design, Tool Implementation, Tool Testing,
Week 4 Report — all completed.

---

## 7. Individual contribution summary

| Member | Task owned | Evidence |
|---|---|---|
| **Frank** (AI Engineering Lead) | Tool design decisions; `ToolPermissions`, `AgentExecutionContext`, `ToolGateway` implementation; pipeline graph wiring by mode | `0cfe353`, `872d096` |
| **Saul** (Application/Integration Lead) | `TavilySearchClient`, `MockSearchClient`; `build_web_search_node`; `build_retrieve_evidence_node` updated for gateway pattern | `0cfe353` |
| **Dorcus** (QA/Security Lead) | Tool Catalogue document; tool test runner; test results table; Week 4 progress report | `docs/tool-catalogue.md`, `scripts/test_tools.py`, `docs/evaluation/week4-tool-testing.md` |

---

## 8. Plan for Week 5 (Agent Architecture and Bounded Autonomy)

- **Frank:** design the agent loop (Sense → Plan → Act → Observe → Stop);
  define maximum iterations and stop conditions; write Agent Task Contract.
- **Saul:** implement the agent loop wired to tools; implement iteration limits
  and human hand-off conditions.
- **Dorcus:** run 3 agent execution traces (successful workflow ×2,
  failure/recovery ×1); save to `evidence/traces/`; document what each trace
  shows; add SSL cert fix to dev environment.
