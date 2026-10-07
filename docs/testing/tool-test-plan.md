# Tool Invocation Test Plan

Failure-mode tests for the tools the agent can call, written against static
fixtures (no network, no live Tavily, no real corpus).

> **Partly superseded, 2026-10-03.** This plan was written against the fixed
> one-claim pipeline. Rows that name `web_search`, `retrieve_evidence` or
> `draft_verdict` as the thing under test no longer describe anything that
> exists: retrieval is now the agent calling `query_corpus` / `query_web`
> from inside its own loop. Their *properties* still hold and are still
> asserted — one layer down. Use this table to work out which property a row
> cared about, then read the assertion in the file named below.
>
> | Superseded rows | Property they cared about | Asserted today in |
> |---|---|---|
> | 1.3, 1.4 | web hits join the evidence, tagged by provenance | `test_pipeline_nodes.py` (evidence accumulation, `source == "web_search"`) |
> | 1.5 | the search answer is not lost before the verdict | `test_agent_tools.py` — the answer is in the payload the model reads |
> | 1.7 | nodes return a delta onto a reduced channel | `test_pipeline_graph.py` — step count and trace across the fan-out |
> | 2.4 | a missing key is loud, not silent | n/a — the loop has no `state["claim"]`; each claim arrives per-task via `Send` |
> | 2.5 | an empty corpus is a valid answer | `test_pipeline_nodes.py` — `test_a_real_empty_search_is_logged_as_a_success` |
> | 2.6, 4.5 | no evidence yields `UNVERIFIED`, never an invented verdict | `test_pipeline_nodes.py` — the degradation cases |
> | 3.4 | a denial is not a transport failure | `test_agent_tools.py` — `test_a_denied_tool_raises_from_the_gateway` |
> | 3.5 | a denied tool is never even offered | `test_agent_tools.py` — the spec-selection cases, plus `test_the_model_is_never_offered_a_denied_tool` |
> | 4.1–4.3 | one provider fault does not end the run | `test_agent_tools.py` — the handler containment cases |
> | 5.8 | a fault raised inside the mapper is contained too | `test_agent_tools.py` — `test_a_malformed_provider_payload_is_contained_too` |
>
> Rows 1.1, 1.2, 1.6, 2.1–2.3, 2.7, 3.1–3.3, 3.6–3.7, 4.4, 4.6 and all of categories 5
> (apart from 5.8) and 6 are unchanged and still live in `test_tool_invocation.py`
> and `test_store_document_approval.py`. The Tavily mapper defects D1–D3 are
> untouched and remain pinned by the `test_GAP_*` cases.

All rows use one worked claim so the expectations stay concrete and comparable:

> **`Museveni is currently well over the 90 years of age mark`**

## Why this claim is the worked example

It is deliberately a claim the system *cannot* settle from its own corpus:

- The controlled corpus is Uganda legislation. It contains nothing about any
  individual's date of birth, so `query_corpus` returns `[]` for this claim.
- The claim is about *current* state of a living person. It is time-sensitive,
  so an answer is only correct if it was retrieved recently.
- The claim is false. Museveni was born 15 September 1944, so he is 82 in
  2026 — not "well over 90".

That combination makes it a good probe: it forces the pipeline to reach the
open web, it makes an empty corpus the *correct* result rather than a failure,
and it shows the tool-permission matrix deciding whether the claim is
answerable at all.

## Test fixtures

No fixture calls a real service. Each is a stub standing in for one port.

| Fixture | Stands in for | Behaviour |
|---|---|---|
| `_StubSearch` | `SearchPort` | Returns one hit for the worked claim (`https://example.org/age`) plus an `answer` string |
| `_EmptySearch` | `SearchPort` | Returns `WebSearchResponse(results=[])` |
| `_UnavailableSearch` | `SearchPort` | Raises `TimeoutError` — models Tavily being down or timing out |
| `_MalformedSearch` | `SearchPort` | Returns a payload with a non-numeric `score`, exercising the mapper |
| `_StubCorpus` | `CorpusPort` | Returns `[]` — models a legislation corpus with nothing on the claim |
| `_StubOperator(answers)` | `UserInteractionPort` | Replays scripted answers through the real `ConsoleUserInteraction` suspend/resume path |

## Category 1 — Normal tool invocation

The happy path: gateway delegates to the port, node turns the response into
evidence, graph state advances.

| # | Test | Call | Expected output | Pass condition |
|---|---|---|---|---|
| 1.1 | Web search returns hits | `execute_web_search(GROUNDED, claim)` | `WebSearchResponse(answer=..., results=[1 hit])` | 1 result, `query` echoed, `answer` non-null |
| 1.2 | Gateway forwards its options | `execute_web_search(..., search_depth="advanced", max_results=5, include_answer="basic")` | Port receives all three kwargs | Stub records identical values; gateway does not drop or rename them |
| 1.3 | Web node appends to existing evidence | `web_search` node with 1 prior corpus doc | `evidence` length 2 | Prior doc still at index 0; new hit at index 1 |
| 1.4 | Web hit is tagged as web evidence | same | `evidence[1].source == "web_search"` | Provenance distinguishes web from corpus |
| 1.5 | Search answer reaches the verdict step | same | `web_answer` set to the port's `answer` | Node stores it under `web_answer`, not lost |
| 1.6 | Corpus search returns chunks | `execute_corpus_search(CORPUS_ONLY, claim, top_k=5)` | `list[dict]` with `title`/`source`/`text`/`score` | Every dict has the 4 keys `retrieve_evidence` indexes |
| 1.7 | Nodes advance the step counter | each node | `steps` increments by 1 | `trace[-1]["node"]` is the node that ran |
| 1.8 | Web hit missing optional `url` | stub returns hit with `url=None` | Document built with `url=None` | No `AttributeError`; URL is not required for a valid hit |

**Note on 1.1:** with the real corpus this claim returns `[]`, not a hit. The
`[1 hit]` expectation is the fixture's contribution, not a claim that the
system can find this person's age in the legislation corpus.

## Category 2 — Missing / invalid params

| # | Test | Call | Expected output | Pass condition |
|---|---|---|---|---|
| 2.1 | Empty query string | `MockSearchClient().search("")` | `ValueError: query must be a non-empty string` | Raised by the client, before any network call |
| 2.2 | Whitespace-only query | `MockSearchClient().search("   ")` | Same `ValueError` | Whitespace is rejected, not treated as a query |
| 2.3 | Missing API key | `TavilySearchClient(api_key="")` | `ValueError: api_key is required to initialise TavilySearchClient` | Fails at construction, so a keyless run never starts |
| 2.4 | Absent `claim` in graph state | `retrieve_evidence` node, state has no `claim` | `KeyError: 'claim'` | Retrieval does **not** silently return `[]`; a wiring bug is loud |
| 2.5 | Corpus returns `[]` | `_StubCorpus` on the worked claim | `evidence == []`, `steps` still increments | Empty is a valid answer, not an error |
| 2.6 | Empty evidence drives the verdict | `draft_verdict` with `evidence == []` | `VerdictCategory.UNVERIFIED`, `confidence=None` | Pipeline declines to assert rather than inventing a verdict |
| 2.7 | Optional hit fields omitted | hit with no `score`/`favicon`/`published_date` | Defaults applied (`score=0.0`, metadata `""`) | Mapper substitutes defaults instead of raising `KeyError` |

**2.4 is intentional asymmetry.** Retrieval treats a missing claim as a
programming error and raises; the web node (3.2) treats an upstream failure
as recoverable and continues. Missing *data* degrades, missing *wiring* does
not.

## Category 3 — Unauthorized requests

Authorization is enforced twice: the graph omits unauthorized tools, and the
gateway re-checks at call time as defense in depth.

| # | Test | Mode → tool | Expected output | Pass condition |
|---|---|---|---|---|
| 3.1 | Corpus-only asking for web search | `CORPUS_ONLY` → `execute_web_search` | `PermissionError: web search is not permitted in mode 'corpus-only'` | Mode named in the message |
| 3.2 | Ungrounded asking for corpus | `UNGROUNDED` → `execute_corpus_search` | `PermissionError: corpus search is not permitted in mode 'ungrounded'` | Mode named in the message |
| 3.3 | Permission matrix is complete | all 3 modes × 2 tools | `grounded` web+corpus; `ungrounded` web only; `corpus-only` corpus only | `ToolPermissions.for_mode` is the single source; no tool is authorized outside its mode |
| 3.4 | Denied web node does not swallow | web node in `CORPUS_ONLY` | `PermissionError` propagates | Distinct from 3.5: a denial is not a transport failure |
| 3.5 | Node is never registered | `build_pipeline_graph(CORPUS_ONLY, ...)` | No `web_search` node in the graph | Layer 1 prevents the call entirely; 3.1/3.4 is layer 2 if wiring is wrong |
| 3.6 | Permissions come from mode, never the model | all modes | Permissions identical regardless of claim text | A model cannot widen its own permissions by asking |
| 3.7 | Approval is separate from permission | `store_document` | Not in `ToolPermissions` | Mode authorization is wiring-time; consent is run-time and orthogonal |

**Why this claim makes 3.1 sharp.** Answering this claim *requires* the open
web. In `CORPUS_ONLY` the correct, intended result is a refusal to use web
search — so the claim resolves `UNVERIFIED` rather than being answered. That
is the permission model working, not a limitation being papered over.

## Category 4 — Unavailable service

Upstream dependency down, slow, or unconfigured. The pipeline must degrade,
not crash.

| # | Test | Condition | Expected output | Pass condition |
|---|---|---|---|---|
| 4.1 | Search times out | `_UnavailableSearch` raises `TimeoutError` | Node returns `evidence` unchanged, `web_answer=None`, `steps` +1 | Run continues to `draft_verdict` |
| 4.2 | Search service errors | Port raises generic `Exception` | Same degradation as 4.1 | Catch-all is intentional: live search must not abort a run |
| 4.3 | Search unavailable in grounded mode | `GROUNDED` + `_UnavailableSearch` | Corpus evidence still used; web contributes nothing | Corpus half of the run is not lost with the web half |
| 4.4 | Corpus store missing | `EmbeddingCorpusRetriever` with non-existent `db_path` | Returns `[]`, never raises | Absent index is not an error at query time |
| 4.5 | Corpus indexed under a different model | meta `model`/`dimensions` mismatch | Returns `[]` | A stale index cannot silently return wrong-space vectors |
| 4.6 | Both sources unavailable | `_UnavailableSearch` + `[]` corpus | `UNVERIFIED` with explanation "No relevant evidence was found" | Honest verdict; `confidence=None` |
| 4.7 | Database write fails | store raises on `save` | `store_status="failed"` | Exception swallowed; the completed verdict still returned |
| 4.8 | SQLite opens lazily | store used without `open()` | Works on first operation | DI singleton needs no explicit lifecycle call |

**4.6 is the worked example's realistic worst case.** Web down and corpus
silent means this claim comes back `UNVERIFIED` — not "false". The system
distinguishes *found nothing* from *found a contradiction*, which is the
property that keeps an outage from manufacturing a wrong verdict.

## Category 5 — Unexpected tool response

Shape the code did not anticipate. This is the weakest category: some shapes
degrade cleanly, three do not.

| # | Test | Hostile payload | Expected output | Pass condition |
|---|---|---|---|---|
| 5.1 | Response is not a dict | Tavily returns an object | `payload = {}` → `results=[]`, `answer=None` | Degrades cleanly |
| 5.2 | `results` key absent | `{"answer": "ok"}` | `results=[]`, `answer="ok"` | Answer preserved even with no hits |
| 5.3 | `results` is `null` | `{"results": None}` | `payload.get(...) or []` → `[]` | `or` fallback handles null |
| 5.4 | Hit has no `url` | `{"title": "A", "content": "c"}` | Hit **dropped**, not mapped | Unciteable result discarded |
| 5.5 | Hit `url` is whitespace | `{"url": "  "}` | Hit dropped | `.strip()` emptiness check |
| 5.6 | `answer` is `0` | `{"answer": 0}` | `answer=None` | Falsy guard, not a crash |
| 5.7 | Hit `score` is a word | `{"url": "...", "score": "high"}` | **`ValueError` escapes** | **GAP** — see below |
| 5.8 | Hit is a string, not a dict | `results: ["just-a-string"]` | **`AttributeError` escapes** | **GAP** — see below |
| 5.9 | `response_time` is a string | `{"response_time": "fast"}` | **`ValueError` escapes** | **GAP** — see below |
| 5.10 | `title` empty | `{"url": "...", "title": ""}` | Title falls back to the URL | Never an empty citation label |

### Known gaps in Category 5

Rows 5.7–5.9 are real defects, confirmed against the current mapper. The
search node's catch-all (4.2) means they will *not* crash an end-to-end run —
the node substitutes an empty response — but they are swallowed at the node
rather than handled at the boundary where they belong:

- **5.7** `float(item.get("score") or 0.0)` raises `ValueError` on a
  non-numeric score. Needs a guarded parse.
- **5.8** `item.get("url")` assumes each element is a dict. Needs a
  `isinstance(item, dict)` guard, or a skip of non-dict entries.
- **5.9** `float(payload["response_time"])` raises `ValueError` on a
  non-numeric time. Same guarded parse as 5.7.

A provider returning `"score": "high"` is entirely plausible — numeric ranking
is not guaranteed. Until these are fixed, a malformed payload costs the whole
web-evidence half of a grounded run while the failure is invisible.

## Category 6 — Human approval flow

Consent for the one side-effecting tool. Exercised through the real
`ConsoleUserInteraction`, so the graph genuinely suspends on `interrupt()` and
the adapter genuinely drives `present`/`collect`.

| # | Test | Operator input | Expected output | Pass condition |
|---|---|---|---|---|
| 6.1 | Operator approves | `y` | Row written; `store_status="stored"`, `store_record_id` set | SQLite row present and readable back |
| 6.2 | Operator refuses | `n` | No write; `store_status="declined"` | Row count unchanged; `store_auto_approved=False` |
| 6.3 | Refusal still returns the verdict | `n` | `Investigation.status=COMPLETED` | Declining a save never discards the analysis |
| 6.4 | Unparseable then valid | `maybe` → `y` | Two prompts; 2nd carries the error and `attempt: 2` | Re-prompt shows `! please answer yes or no` and `attempt 2 of 3` |
| 6.5 | Retries exhausted | `what` × 3 | `store_status="declined"` | Never resolved from the fail-open default |
| 6.6 | Operator vanishes (stdin EOF) | no input, `EOFError` | `store_status="declined"` | Dead terminal cannot approve a write |
| 6.7 | Deliberate bare Enter | `Enter` | Default applied, row written | Enter is an answer; EOF is not |
| 6.8 | Non-interactive run | API request, no prompt | `store_status="stored"`, `store_auto_approved=True` | Unattended runs are never blocked by a gate |
| 6.9 | Gate disabled | `TOOL_APPROVAL_REQUIRED=false` | No prompt at all | Consent layer bypassed; write still happens |
| 6.10 | No store wired | adapter without `store` | `store_status="skipped"`, node unregistered | A run with no persistence never asks about a write |
| 6.11 | Approval prompt names the target | `y` | Prompt contains claim text, mode, verdict category | Consent is informed, not a blind y/n |

A bare Enter (6.7) and stdin EOF (6.6) must stay distinguishable: one is a
deliberate answer that takes the default, the other is nobody answering.
Collapsing them into "empty input" is what turns a dead terminal into a
silent approval.

**The asymmetry that matters.** Question defaults are fail-*open* (`True`) so
an unattended run is never blocked. That default is applied **only** when
nobody was available to ask. A prompt a human never actually answered —
retries exhausted (6.5) or stdin EOF (6.6) — resolves to a refusal. Without
that distinction, a typo or a closed terminal approves a database write.

## Summary table

| Category | Cases | Clean pass | Known gaps | Gate is load-bearing |
|---|---|---|---|---|
| 1. Normal invocation | 8 | 8 | 0 | No |
| 2. Missing params | 7 | 7 | 0 | No |
| 3. Unauthorized | 7 | 7 | 0 | **Yes** — modes gate which tools exist |
| 4. Unavailable service | 8 | 8 | 0 | No |
| 5. Unexpected response | 10 | 7 | **3** (5.7, 5.8, 5.9) | No |
| 6. Human approval | 11 | 11 | 0 | **Yes** — gates the only write |
| **Total** | **51** | **48** | **3** | |

## Running these

The suite is stdlib `unittest`, one file per unit, run individually —
`tests/unit` is not an importable package, so `discover` fails:

```bash
for f in tests/unit/test_*.py; do PYTHONPATH=. .venv/bin/python "$f"; done
```

## What a reader should take away

1. Authorization is enforced twice and independently — omit the tool *and*
   re-check at call time (3.5 / 3.1).
2. Missing data degrades; missing wiring raises (2.4 vs 4.1). A silent `[]`
   from retrieval is a bug, a silent `[]` from web search is a design choice.
3. The one side effect in the system is behind an explicit consent gate, and
   an unanswered prompt refuses rather than assumes (6.5, 6.6).
4. Outages produce `UNVERIFIED`, not a verdict — the system does not
   manufacture conclusions when its sources are down (4.6).
5. Provider response validation is the weak spot: 5.7–5.9 turn a plausible
   payload into a silently lost web-evidence half. Worth fixing before any
   run depends on live search.
