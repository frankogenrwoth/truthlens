# TruthLens Tool Catalogue

**Week:** 4 — Tools and Function Calling
**Date:** 2026-09-25
**Owner:** AI Engineering Lead / QA Lead

---

## Overview

TruthLens exposes two retrieval tools to its pipeline. Both tools are
accessed exclusively through the `ToolGateway`
(`src/infrastructure/tool_gateway.py`), which enforces an authorization
check before every call. The model never calls tools directly — the pipeline
nodes call the gateway, which checks permissions derived from the active
`RetrievalMode` before delegating to the underlying infrastructure.

---

## Tool Allow-List

Tool availability is determined by `RetrievalMode`, set by the caller at
request time. The model cannot change the mode.

| Mode | `query_corpus` | `web_search` |
|---|---|---|
| `corpus-only` | ✅ Allowed | ✗ Denied |
| `ungrounded` | ✗ Denied | ✅ Allowed |
| `grounded` | ✅ Allowed | ✅ Allowed |

Authorization is enforced in two places (defense in depth):
1. **Graph level** — `build_pipeline_graph()` only adds tool nodes permitted
   by `ToolPermissions.for_mode(mode)`, so unauthorized nodes never exist in
   the compiled graph.
2. **Gateway level** — `ToolGateway.execute_corpus_search()` and
   `ToolGateway.execute_web_search()` raise `PermissionError` if the
   permission flag is `False`, even if a node was somehow wired incorrectly.

Source: `src/domain/permissions.py`, `src/infrastructure/pipeline/graph.py`,
`src/infrastructure/tool_gateway.py`

---

## Tool 1 — query_corpus

### Purpose

Searches the TruthLens controlled knowledge corpus for document chunks
semantically relevant to a claim. Returns ranked evidence grounded in
authoritative Ugandan government and fact-check documents.

### When it is called

Node 2 (`retrieve_evidence`) in `corpus-only` and `grounded` modes.

### Input Schema

| Field | Type | Required | Description |
|---|---|---|---|
| `query` | `str` | Yes | The raw claim string to search against |
| `top_k` | `int` | No (default: 5) | Maximum number of chunks to return |

Validation: query must be a non-empty string. If the embeddings database
does not exist or was built with a different model/dimension configuration,
the tool returns an empty list rather than raising.

### Output Schema

Returns a `list[dict]`, each item containing:

| Field | Type | Description |
|---|---|---|
| `title` | `str` | Human-readable document title |
| `source` | `str` | Relative path of the source file in the corpus |
| `url` | `str \| None` | Source URL from corpus metadata |
| `text` | `str` | The chunk text |
| `score` | `float` | Cosine similarity score (0.0 – 1.0) |
| `metadata` | `dict` | Full parsed metadata header (id, org, tier, area) |

### Authorization

Requires `ToolPermissions.corpus_search == True`.
Denied in `ungrounded` mode — raises `PermissionError`.

### Failure Behaviour

| Condition | Behaviour |
|---|---|
| Empty query string | Returns `[]` immediately |
| `embeddings.db` does not exist | Returns `[]` |
| Index built with different model/dims | Returns `[]` (drift guard) |
| Database read error | Returns `[]` (exception swallowed at retriever level) |
| `PermissionError` (wrong mode) | Raised — propagates up, aborts pipeline |

### Implementation

- Gateway method: `ToolGateway.execute_corpus_search()`
- Underlying port: `EmbeddingCorpusRetriever.search()`
- Files: `src/infrastructure/tool_gateway.py`,
  `src/infrastructure/vector_corpus.py`

---

## Tool 2 — web_search

### Purpose

Queries the open web via the Tavily Search API to retrieve live evidence
beyond the controlled corpus. Used when the corpus alone is insufficient
or when grounding in current web sources is required.

### When it is called

Node 3 (`web_search`) in `ungrounded` and `grounded` modes.

### Input Schema

| Field | Type | Required | Description |
|---|---|---|---|
| `query` | `str` | Yes | The raw claim string to search |
| `search_depth` | `str` | No (default: `"advanced"`) | Tavily depth: `"basic"` or `"advanced"` |
| `max_results` | `int` | No (default: 5) | Maximum web results to return |
| `include_answer` | `bool \| str` | No (default: `"basic"`) | Whether Tavily returns a synthesised answer |

Validation: query must be a non-empty string.

### Output Schema

Returns a `WebSearchResponse` dataclass:

| Field | Type | Description |
|---|---|---|
| `query` | `str` | The query as submitted |
| `answer` | `str \| None` | Tavily's synthesised answer (if requested) |
| `results` | `list[WebSearchResult]` | Individual web result hits |
| `response_time` | `float \| None` | Tavily API response time in seconds |
| `request_id` | `str \| None` | Tavily request identifier |

Each `WebSearchResult` contains: `title`, `url`, `content`, `score`,
`published_date`, `favicon`, `result_id`.

### Authorization

Requires `ToolPermissions.web_search == True`.
Denied in `corpus-only` mode — raises `PermissionError`.

### Side Effects

This tool makes an outbound network request to the Tavily API. It is the
only tool in the system with an external side effect. No records are written;
the tool is read-only from the system's perspective.

### Failure Behaviour

| Condition | Behaviour |
|---|---|
| Empty query string | Raises `ValueError` |
| Invalid / expired API key | Raises `InvalidAPIKeyError` from Tavily SDK |
| Network timeout / Tavily unavailable | Exception caught in node — returns empty `WebSearchResponse`, pipeline continues |
| `PermissionError` (wrong mode) | Raised — propagates up, aborts pipeline |
| Malformed Tavily response | `results` defaults to `[]`, `answer` to `None` |

The `web_search` node (`build_web_search_node`) catches all non-permission
exceptions so a Tavily outage degrades gracefully to no web evidence rather
than aborting the investigation.

### Implementation

- Gateway method: `ToolGateway.execute_web_search()`
- Underlying client: `TavilySearchClient` (live) / `MockSearchClient` (offline)
- Files: `src/infrastructure/tool_gateway.py`,
  `src/infrastructure/search_client.py`

---

## Human Approval

Neither tool creates records or modifies state outside the pipeline run.
`web_search` is the only tool with an external network side effect but it is
read-only. Human approval is therefore not required before tool invocation in
the current design.

The mode itself acts as the human-controlled authorization gate — the caller
selects `corpus-only`, `ungrounded`, or `grounded` at request time, which
determines which tools are available for that run. The model cannot escalate
its own permissions.

---

## Source File Index

| File | Role |
|---|---|
| `src/domain/permissions.py` | `ToolPermissions` — allow-list derived from mode |
| `src/domain/models.py` | `RetrievalMode`, `WebSearchResponse`, `WebSearchResult`, `EvidenceDocument` |
| `src/infrastructure/tool_gateway.py` | `ToolGateway` — permission enforcement + delegation |
| `src/infrastructure/vector_corpus.py` | `EmbeddingCorpusRetriever` — corpus search implementation |
| `src/infrastructure/search_client.py` | `TavilySearchClient` / `MockSearchClient` |
| `src/infrastructure/pipeline/graph.py` | Graph-level tool registration by mode |
| `src/infrastructure/pipeline/nodes.py` | `build_retrieve_evidence_node`, `build_web_search_node` |
