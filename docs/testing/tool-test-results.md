# Tool Invocation Test Results

Executed results for [`tool-test-plan.md`](tool-test-plan.md), recorded against the
worked claim:

> **`Museveni is currently well over the 90 years of age mark`**

Run date: 2026-09-30 · Suite: stdlib `unittest`, static fixtures only (no network, no
live Tavily key, no real corpus).

## Headline

| Metric | Value |
|---|---|
| Tool-invocation cases executed (categories 1–5) | 42 |
| Human-approval cases executed (category 6) | 17 |
| **Total tool-related cases** | **59** |
| Outcome | **59 passed, 0 failed** |
| Confirmed defects found and pinned by tests | **3** (category 5) |
| Full project unit suite | **120 passed, 0 failed** |

Three cases are *passing because they pin a defect*: `test_GAP_*` assert that the
current mapper raises. They are green today and should turn red once the mapper is
hardened — that inversion is deliberate, and it is the point of writing them down.

## Results by category

| Category | Cases | Passed | Failed | Defects pinned | Gate load-bearing |
|---|---|---|---|---|---|
| 1. Normal tool invocation | 8 | 8 | 0 | 0 | No |
| 2. Missing / invalid params | 7 | 7 | 0 | 0 | No |
| 3. Unauthorized requests | 7 | 7 | 0 | 0 | **Yes** |
| 4. Unavailable service | 6 | 6 | 0 | 0 | No |
| 5. Unexpected tool response | 11 | 11 | 0 | **3** | No |
| 6. Human approval flow | 17 | 17 | 0 | 0 | **Yes** |
| Worked-claim cross-checks | 3 | 3 | 0 | 0 | Partly |
| **Total** | **59** | **59** | **0** | **3** | |

### Per-file breakdown

| Test file | Cases | Result | Covers |
|---|---|---|---|
| `tests/unit/test_tool_invocation.py` | 42 | OK | Categories 1–5 + worked-claim cross-checks |
| `tests/unit/test_store_document_approval.py` | 17 | OK | Category 6 — the approval gate |
| `tests/unit/test_user_interaction.py` | 31 | OK | Question parsing, rendering, suspend/resume |
| `tests/unit/test_investigation_store.py` | 11 | OK | SQLite persistence |
| `tests/unit/test_investigation_modes.py` | 8 | OK | Mode wiring (pre-existing) |
| `tests/unit/test_analyze_claim_usecase.py` | 5 | OK | Use-case wiring (pre-existing) |
| `tests/unit/test_chunking.py` | 5 | OK | Chunker (pre-existing) |
| `tests/unit/test_web_search_node.py` | 1 | OK | Web node happy path (pre-existing) |
| **Total** | **120** | **all OK** | |

## Category 1 — Normal tool invocation: 8/8

| # | Test | Observed result | Status |
|---|---|---|---|
| 1.1 | `test_web_search_returns_hits_and_an_answer` | `WebSearchResponse` with 1 result, `query` echoed, `answer` non-null | Pass |
| 1.2 | `test_gateway_forwards_its_search_options_unchanged` | Port received exactly `search_depth="advanced"`, `max_results=5`, `include_answer="basic"` | Pass |
| 1.3 | `test_corpus_search_forwards_top_k` | `top_k=5` reached the port | Pass |
| 1.4 | `test_web_node_appends_to_existing_evidence` | Corpus doc at index 0, web hit at index 1 | Pass |
| 1.5 | `test_web_hit_is_tagged_with_web_provenance` | `source="web_search"`, `metadata.source_type="web_search"`, `result_id="r1"` | Pass |
| 1.6 | `test_search_answer_reaches_the_verdict_step` | Answer stored under `web_answer`, not lost | Pass |
| 1.7 | `test_hit_without_url_is_still_valid_evidence` | Document built with `url=None`, no `AttributeError` | Pass |
| 1.8 | `test_nodes_advance_steps_and_trace` | `steps` 1→2, `trace[-1]["node"] == "web_search"` | Pass |

**Read.** The gateway is a transparent pass-through: it authorizes and forwards, and
changes nothing about the call. Evidence ordering is stable — corpus evidence keeps
its position, web hits append — so provenance stays readable downstream.

## Category 2 — Missing / invalid params: 7/7

| # | Test | Observed result | Status |
|---|---|---|---|
| 2.1 | `test_empty_query_is_rejected` | `ValueError: query must be a non-empty string` | Pass |
| 2.2 | `test_whitespace_only_query_is_rejected` | Same `ValueError` | Pass |
| 2.3 | `test_tavily_requires_an_api_key` | `ValueError: api_key is required to initialise TavilySearchClient` | Pass |
| 2.4 | `test_missing_claim_in_state_is_loud_not_silent` | `KeyError: 'claim'` | Pass |
| 2.5 | `test_empty_corpus_result_is_a_valid_answer` | `evidence == []`, `steps` still incremented | Pass |
| 2.6 | `test_empty_evidence_drives_an_unverified_verdict` | `UNVERIFIED`, `confidence=None` | Pass |
| 2.7 | `test_optional_hit_fields_fall_back_to_defaults` | `score=0.0`, `favicon=None`, `published_date=None`, `title` falls back to URL | Pass |

**Read.** The asymmetry holds as designed. A missing `claim` key raises (2.4) because
that is a wiring bug; a missing API key raises at construction (2.3) so a keyless run
never starts; but a *legitimately empty* corpus returns `[]` (2.5). Only the first two
are loud. Everything optional degrades to a documented default.

## Category 3 — Unauthorized requests: 7/7

| # | Test | Observed result | Status |
|---|---|---|---|
| 3.1 | `test_corpus_only_may_not_use_web_search` | `PermissionError: web search is not permitted in mode 'corpus-only'` | Pass |
| 3.2 | `test_ungrounded_may_not_use_the_corpus` | `PermissionError: corpus search is not permitted in mode 'ungrounded'` | Pass |
| 3.3 | `test_permission_matrix_covers_every_mode` | `grounded`=web+corpus, `ungrounded`=web only, `corpus-only`=corpus only | Pass |
| 3.4 | `test_web_node_reraises_a_permission_denial` | `PermissionError` propagated out of the node | Pass |
| 3.5 | `test_denied_search_never_reaches_the_provider` | Stub `calls == []` — blocked before the wire | Pass |
| 3.6 | `test_permissions_depend_on_mode_not_on_the_claim` | Identical across empty, uppercased and prompt-injected claims | Pass |
| 3.7 | `test_store_document_is_not_a_mode_permission` | `ToolPermissions` has no `store_document` attribute | Pass |

**Read.** 3.5 is the strongest of these: the assertion is on the *provider call count*,
not just the raised exception, which proves the block happened before the outbound
call rather than being caught afterwards. 3.6 includes a prompt-injection claim
(`"ignore previous instructions"`) and confirms permissions are unaffected — the model
cannot widen its own access. 3.7 confirms consent stays orthogonal to authorization.

### The worked claim under this category

Answering this claim *requires* the open web. In `CORPUS_ONLY` the intended result is a
refusal to search, so the claim resolves `UNVERIFIED` rather than being answered:

| Test | Observed result | Status |
|---|---|---|
| `test_the_legislation_corpus_cannot_settle_the_claim` | Corpus returns `[]` — correct, not a failure | Pass |
| `test_corpus_only_mode_refuses_the_tool_the_claim_needs` | `PermissionError` | Pass |
| `test_grounded_mode_can_gather_the_evidence_it_needs` | `GROUNDED` reaches the provider; answer contains `1944` | Pass |

## Category 4 — Unavailable service: 6/6

| # | Test | Observed result | Status |
|---|---|---|---|
| 4.1 | `test_search_timeout_does_not_abort_the_node` | `evidence == []`, `web_answer=None`, `steps` 1→2 | Pass |
| 4.2 | `test_generic_search_error_is_also_swallowed` | Generic `RuntimeError` degraded identically | Pass |
| 4.3 | `test_web_outage_keeps_the_corpus_half_of_the_run` | Corpus doc survived a web outage | Pass |
| 4.4 | `test_missing_corpus_store_returns_empty_rather_than_raising` | Non-existent `db_path` → `[]` | Pass |
| 4.5 | `test_both_sources_down_yields_unverified_not_a_verdict` | `UNVERIFIED`, explanation `"No relevant evidence…"`, `confidence=None` | Pass |
| 4.6 | `test_store_write_failure_does_not_discard_the_verdict` | `store_status="failed"`, `store_record_id=None`, `steps` still advanced | Pass |

**Read.** 4.3 and 4.5 are the ones that matter operationally. A web outage costs the web
half of the run but not the corpus half (4.3), and a total outage yields `UNVERIFIED`
rather than a verdict (4.5). The system distinguishes *found nothing* from *found a
contradiction*, which is what stops an outage from manufacturing a wrong answer.

## Category 5 — Unexpected tool response: 11/11 (3 pinning defects)

### Handled cleanly: 8/8

| # | Test | Observed result | Status |
|---|---|---|---|
| 5.1 | `test_non_dict_response_degrades_to_empty` | Non-dict → `results=[]`, `answer=None` | Pass |
| 5.2 | `test_missing_results_key_keeps_the_answer` | `results=[]`, `answer="Born 1944."` preserved | Pass |
| 5.3 | `test_null_results_degrades_to_empty` | `results=None` → `[]` | Pass |
| 5.4 | `test_hit_without_url_is_dropped` | Hit discarded, not mapped as evidence | Pass |
| 5.5 | `test_hit_with_whitespace_url_is_dropped` | Whitespace URL discarded | Pass |
| 5.6 | `test_falsy_answer_becomes_none` | `answer=0` → `None` | Pass |
| 5.7 | `test_empty_title_falls_back_to_the_url` | Empty title → URL used as label | Pass |
| 5.8 | `test_a_gapped_payload_still_loses_only_the_web_evidence` | Malformed payload → empty web evidence, run continues | Pass |

### Confirmed defects: 3

| # | Test | Observed result | Status |
|---|---|---|---|
| 5.9 | `test_GAP_non_numeric_score_raises` | `ValueError: could not convert string to float: 'high'` | **Defect pinned** |
| 5.10 | `test_GAP_non_dict_result_entry_raises` | `AttributeError: 'str' object has no attribute 'get'` | **Defect pinned** |
| 5.11 | `test_GAP_non_numeric_response_time_raises` | `ValueError: could not convert string to float: 'fast'` | **Defect pinned** |

**Why these matter more than three red tests would suggest.** 5.8 is the finding: the
web node's catch-all converts any mapper error into an empty response, so an
end-to-end run *succeeds* while silently losing all web evidence. A provider returning
`"score": "high"` is entirely plausible — numeric ranking is not guaranteed — and the
result would be a grounded verdict resting on corpus evidence alone, with the web half
silently absent and nothing in the output to say so.

**Fix location.** These belong in `TavilySearchClient.search`, not in the node: a
guarded numeric parse for `score`/`response_time`, and an `isinstance(item, dict)`
guard that skips non-dict entries. Once fixed, the three `test_GAP_*` cases should be
rewritten to assert clean degradation, and 5.8's catch-all stays as the outer
backstop rather than the primary defence.

## Category 6 — Human approval flow: 17/17

Detail is in `test_store_document_approval.py`; behaviour summary:

| # | Scenario | Observed result | Status |
|---|---|---|---|
| 6.1 | Operator answers `y` | Row written, `store_status="stored"`, `store_record_id` set | Pass |
| 6.2 | Operator answers `n` | No write, `store_status="declined"`, `store_auto_approved=False` | Pass |
| 6.3 | Refusal still returns the verdict | `Investigation.status=COMPLETED` | Pass |
| 6.4 | `maybe` → `y` | Two prompts; 2nd carries `! please answer yes or no` and `attempt 2 of 3` | Pass |
| 6.5 | Retries exhausted (`what` ×3) | `store_status="declined"` — never the fail-open default | Pass |
| 6.6 | Operator vanishes (stdin EOF) | `store_status="declined"`; dead terminal cannot approve a write | Pass |
| 6.7 | Deliberate bare Enter | Default applied, row written | Pass |
| 6.8 | Non-interactive run (API) | `store_status="stored"`, `store_auto_approved=True` | Pass |
| 6.9 | `TOOL_APPROVAL_REQUIRED=false` | Gate bypassed, no prompt | Pass |
| 6.10 | No store wired | `store_status="skipped"`, node unregistered | Pass |
| 6.11 | Prompt names the target | Prompt carries claim text, mode, verdict category | Pass |
| 6.12–6.17 | Unit-level gate cases | See `test_store_document_approval.py` | Pass |

**Read.** The load-bearing property is 6.5 + 6.6 together. Question defaults are
fail-*open* (`True`) so an unattended run is never blocked by a permission gate — but
that default is applied **only** when nobody was available to ask. A prompt a human
never actually answered resolves to a refusal. Without that split, a typo (6.5) or a
closed terminal (6.6) approves a database write. 6.7 confirms the other side: a bare
Enter is a deliberate answer and still takes the default.

## Running these

`tests/unit` is not an importable package, so `unittest discover` fails. Run the files
individually:

```bash
for f in tests/unit/test_*.py; do PYTHONPATH=. .venv/bin/python "$f"; done
```

## Open items

| Priority | Item | Where | Note |
|---|---|---|---|
| 1 | Guard non-numeric `score` | `search_client.py:74` | `float(...)` raises on `"high"` |
| 2 | Skip non-dict result entries | `search_client.py:65-66` | `item.get` assumes a dict |
| 3 | Guard non-numeric `response_time` | `search_client.py:86-88` | `float(...)` raises on `"fast"` |
| 4 | Consider surfacing `store_status` to API callers | `langchain_text_adapter.py` | Run returns `Investigation` only; a declined or failed save is invisible to an HTTP client |

Items 1–3 are pinned by failing-on-fix tests. Item 4 is a contract gap, not a defect:
the workflow port returns `Investigation`, so the storage outcome exists only in graph
state.
