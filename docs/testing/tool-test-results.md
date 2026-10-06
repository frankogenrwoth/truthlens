# Tool Invocation Test Results

Executed results for [`tool-test-plan.md`](tool-test-plan.md), recorded against the
worked claim:

> **`Museveni is currently well over the 90 years of age mark`**

Run date: 2026-09-30 · Suite: stdlib `unittest`, static fixtures only (no network, no
live Tavily key, no real corpus).

> **Addendum, 2026-10-03 — the numbers below describe a suite that no longer exists in
> this form.** The multi-claim rewrite removed the fixed `web_search` / `retrieve_evidence`
> / `draft_verdict` nodes, and with them the 14 node-level cases in `test_tool_invocation.py`
> and the whole of `test_web_search_node.py`. Cases 1.4–1.8, 2.4–2.6, 3.4, 4.1–4.3, 4.5 and
> 5.8 in the tables below were deleted; the properties they guarded now live one layer down,
> in `test_agent_tools.py` (does the handler contain a fault?) and `test_pipeline_nodes.py`
> (does the agent loop survive it?). The counts are left as recorded rather than recomputed,
> because this file is a snapshot of one dated run. See `tool-test-plan.md` for the current
> state of each category.

## Headline

| Metric | Value |
|---|---|
| Tool-invocation cases executed (categories 1–5) | 39 |
| Worked-claim cross-checks | 3 |
| Human-approval cases executed (category 6) | 17 |
| **Total tool-related cases** | **59** |
| Outcome | **59 passed, 0 failed** |
| Confirmed defects found and pinned by tests | **3** (category 5) |
| Full project unit suite | **120 passed, 0 failed** |

All 59 come from two files: `test_tool_invocation.py` (42) and `test_store_document_approval.py`
(17). Categories 1–5 alone are 39; the remaining 3 are the worked-claim cross-checks, which sit
in category 3 because they exercise the permission matrix against a claim that turns out to be
unanswerable within it. The per-file and per-category tables below are the authoritative
breakdown and they reconcile.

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
| 6.12 | `test_asks_a_yes_no_permission_question_naming_the_tool` | Question is a yes/no naming the tool it gates | Pass |
| 6.13 | `test_refusal_is_reported_as_not_approved` | `auto_approved=False` on refusal | Pass |
| 6.14 | `test_failure_to_ask_refuses_rather_than_writing` | Questioner raising → refuse, no write | Pass |
| 6.15 | `test_a_default_of_false_makes_non_answers_refuse` | Inverting the default flips retry-exhaustion to refusal | Pass |
| 6.16 | `test_writes_through_to_a_real_sqlite_store` | Approved write lands in a real SQLite file, row readable back | Pass |
| 6.17 | `test_storage_failure_is_recorded_not_raised` | Store raises → `store_status="failed"`, verdict survives | Pass |

The class split is `PipelineApprovalGateTest` (6, whole-graph), `RequireApprovalTest` (4, the gate
contract), `StoreDocumentNodeTest` (7, the node itself). Bare Enter (6.7) is not a separate
fixture — the scripted questioner returns `Answer(id, "", default, auto=True)` whenever the next
scripted answer is empty, so the default path is exercised by every case that does not script an
explicit answer. `test_a_default_of_false_makes_non_answers_refuse` (6.15) then proves the same
path flips behaviour when the default is inverted, which is what makes 6.7 meaningful rather
than incidental.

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

## Why this worked claim was chosen

> **`Museveni is currently well over the 90 years of age mark`**

Everything in this suite runs against one claim rather than a spread of easy ones. That was
deliberate, because a claim that the system *can* answer tests almost nothing — a green run
proves only that the happy path still works. This claim is chosen to make three things visible at
once.

**The corpus genuinely cannot settle it.** Ugandan legislation does not record anyone's date of
birth, so `corpus_search` returns `[]`. That is the *correct* answer, and it is the case that
separates "found nothing" from "searched and failed" — a retriever that returned a weak match
here would be worse than one that returns nothing. Test 3.x
`test_the_legislation_corpus_cannot_settle_the_claim` pins this, so a future retriever change that
starts returning spurious hits fails loudly instead of quietly degrading.

**It forces the web tool.** The only way to answer is the open web, which means the permission
matrix gets to decide whether the claim is answerable *at all* — not merely how well it is
answered. In `CORPUS_ONLY` the correct outcome is a refusal to search, yielding `UNVERIFIED`.
That is the sharpest available demonstration that authorization is a real constraint on
answerability and not a policy note: a run that *could* have answered, and deliberately does not,
is a stronger artefact than any assertion that it is not allowed to.

**It is a moving target.** "Currently", "well over", "the 90 years of age mark" are all
time-dependent and imprecise. A correct system should not be pinned to one verdict. This keeps
the tests honest about the difference between retrieving a fact and reasoning about a claim, and
it will not silently rot as time passes.

The claim is a genuine weak point rather than a flattering one, which is the point. Every result
below was recorded against a case the system cannot fully settle.

## Traceability to the brief

Week 4 activity 4 asks for four named classes of test. Each maps to a category, and each is
covered by assertions rather than by code inspection alone.

| Brief activity 4 requirement | Category | Cases | Covered by |
|---|---|---|---|
| Missing parameters | 2 | 7 | 2.1–2.5 reject or default; 2.7 optional-field fallbacks |
| Unauthorized requests | 3 | 7 | 3.1–3.7, incl. call-count proof (3.5) and injection resistance (3.6) |
| Unavailable services | 4 | 6 | 4.1–4.6, incl. partial (4.3) and total outage (4.5) |
| Unexpected tool responses | 5 | 11 | 5.1–5.8 degrade; 5.9–5.11 pin three real defects |

The other two Week 4 activities also have evidence here, though not as test categories:

| Brief requirement | Evidence |
|---|---|
| Activity 5 — human approval before a higher-impact action | Category 6 (17 cases) against the `store_document` write |
| Activity 2 — tools invoked through the orchestration layer | Categories 1 and 4 run the compiled graph, not the gateway in isolation |

Note that the brief asks for approval "before any higher-impact action". `store_document` is
that action: the only tool in the system that writes. Both retrieval tools are read-only, so
there is nothing higher-impact for the gate to protect yet. The gate is built and proven against
the one write that exists, ahead of the writes that will follow it.

## Defect triage

The three defects are not equal. Ranking them by what they would cost in production:

| # | Defect | Location | Trigger | Production impact | Severity |
|---|---|---|---|---|---|
| D1 | Non-numeric `score` | `search_client.py:74` | Provider returns `"score": "high"` | Whole web half silently dropped by the node's catch-all; grounded verdict rests on corpus alone with no signal the web evidence is gone | **High** |
| D2 | Non-dict result entry | `search_client.py:65-66` | `results: ["just-a-string"]` | Same catch-all consequence; one malformed entry poisons every sibling result in the payload | **High** |
| D3 | Non-numeric `response_time` | `search_client.py:86-88` | Provider returns `"response_time": "fast"` | Cosmetic-only field, but it aborts the mapper *after* results are built, so it discards good evidence over a timing value | **Medium** |

D3 is worth separating from D1/D2 precisely because it is low-consequence in itself and high-
consequence by position: it is the last field parsed, so it throws away already-valid hits. A
defect that discards correct work is worse than one that returns nothing, because nothing is
visible to the user either way.

All three share one root cause: **the mapper trusts the provider's types.** Tavily documents
numeric fields, but the contract is not enforced at the boundary, and a single unexpected type
escapes as an exception rather than as a handled degradation.

D1 and D2 share a second-order problem, which is the actual finding. Neither is visible from the
outside. The node's catch-all converts both into a clean empty response, so the run reports
success. Without 5.8, this would have shipped as a silent evidence-loss bug rather than a red
test.

## Evidence scope — what these results do and do not establish

Stated plainly so the results are not read as broader than they are.

**Established:**

- Authorization is enforced before the outbound call, not after it (3.5).
- Permissions are unaffected by claim content, including injected instructions (3.6).
- Authorization and consent are independent axes (3.7, and the whole of category 6).
- Retrieval problems degrade to "no evidence"; they do not degrade to a verdict (4.5, 2.6).
- The approval gate cannot be coerced into approving by a typo, a closed terminal, or a
  questioner that itself fails (6.5, 6.6, 6.14).

**Not established — outside what this suite can show:**

- **No live provider call was made.** Every test uses static fixtures. The real Tavily response
  shape is asserted against, not observed. If the production contract differs, these tests will
  not notice.
- **No test writes to the live corpus or embeddings database.** Category 4's corpus failures use
  a non-existent path or a stub, so the real indexer and the real retriever are exercised
  separately, never together.
- **D3 is a real defect but the suite has not shown it occurring in the wild.** It is reachable
  from a plausible provider response; no production incident is claimed.
- **Timing is not asserted anywhere.** The suite runs in roughly three tenths of a second
  because there is no network, so the run says nothing about production latency.
- **Concurrency and multi-run isolation are untested.** Every case is single-threaded with
  scripted input.

**Determinism.** No test depends on wall-clock time, random seeds, network reachability, or a
configured API key. The suite is hermetic and re-runnable, and it produces the same 120 results
on any machine with the virtualenv present. That is what makes the three `test_GAP_*` cases
trustworthy as pins: they fail and pass deterministically.

## Regression risk in the current state

The three `test_GAP_*` cases assert that the mapper **raises**. This is deliberate and should not
be "fixed" by editing the tests to match current behaviour — that would destroy the only record
that these defects exist.

The correct sequence when the mapper is hardened:

1. Add the guards in `TavilySearchClient.search`.
2. Rewrite `test_GAP_*` to assert clean degradation (the names should change; `GAP` should not
   survive into a fixed codebase).
3. Confirm 5.8 still passes. It should, but only as the outer backstop — if 5.8 starts doing the
   work on its own, the guards were not added and the tests were weakened instead.
4. Re-record this results table with the new case names and a new run date.

Anyone reviewing this file after a fix should expect the counts to change. Unexplained drift
between this table and a later run is itself a finding.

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
