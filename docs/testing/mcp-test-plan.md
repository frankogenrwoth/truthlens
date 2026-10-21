# MCP Interface Test Plan

**Task:** 25.5 — Test integration failure
**Owner:** QA Lead
**Companion documents:** [the interface specification](../architecture/mcp-interface.md) ·
[the results](mcp-test-results.md)

What happens when the MCP interface is used wrongly, and what happens when the
work behind it fails.

---

## Scope

Three kinds of test, in three files:

| File | What it covers | How it runs |
|---|---|---|
| `tests/unit/test_mcp_tools.py` | The **contract and the boundary**: what the surface claims about modes, input sizes, persistence and untrusted content | In-process, no protocol |
| `tests/unit/test_mcp_failures.py` | The **failure matrix** below | Protocol failures against the real server over a real pipe; tool failures in memory against a server wired to fail on purpose |
| `tests/unit/test_mcp_roundtrip.py` | The **surface a client sees**: handshake, catalogue, a call of each tool, the resources, the prompt | The real server, spawned as a child process, spoken to over pipes |

The split is deliberate. A protocol failure can only be provoked by sending
malformed bytes, so those cases need a real pipe. A tool failure is easier to
provoke exactly when the toolset is a fake that fails on demand, so those
cases run in memory and stay fast. The round-trip test covers the path a
real client takes, so the three together leave no gap between "the unit
behaves" and "the interface behaves".

Nothing in the suite needs a network, a provider key or an indexed corpus. The
server under test is started with the mock LLM and the mock embedding client
and a throwaway database.

---

## Fixtures

Each fixture stands in for one port. None of them calls a real service.

| Fixture | Stands in for | Behaviour |
|---|---|---|
| `_FixedWorkflow` | `ClaimAnalysisWorkflow` | Returns a completed investigation with one sub-claim, one citation and one evidence item |
| `_RaisingWorkflow` | `ClaimAnalysisWorkflow` | Raises `RuntimeError("the model provider is unreachable")` — models a provider that is down |
| `_SlowWorkflow` | `ClaimAnalysisWorkflow` | Sleeps, then fails — models a call that overruns its deadline |
| `_EmptyCorpus` | `CorpusPort` | Returns `[]` — models a corpus that is not indexed, or is indexed under another embedding model |
| `_BrokenStore` | `InvestigationStore` | Raises `OSError("the database is locked")` on every read |
| `_FakeStore` | `InvestigationStore` | In-memory, and records any write — the fixture that proves the surface never writes |
| `_ServerProcess` | The server itself | Starts `python -m src --mcp` as a child process and speaks raw JSON-RPC to its pipes |

The degraded-run fixture (`_degraded_investigation`) is a completed
investigation whose verdict is `unverified` and whose `stop_reason` is
`model_error` — the shape the pipeline produces when its evidence source is
down.

---

## The failure matrix

Twelve failure modes, each with what the client should see and the case that
asserts it. The "expected" column is the behaviour the interface
*specification* calls for; where the SDK's actual behaviour differs from the
obvious JSON-RPC answer, the difference is noted in the case and in the
results document.

### Category A — Protocol failures (the request is wrong)

| # | Failure | Expected | Asserted in |
|---|---|---|---|
| **F1** | A line that is not JSON at all | The client is told the line was refused, and the server keeps serving | `test_f1_malformed_json_is_reported_and_the_server_survives` |
| **F2** | A well-formed message that is not a JSON-RPC request | Same as F1 | `test_f2_a_message_that_is_not_a_request_is_refused` |
| **F3** | A method the server does not implement | A JSON-RPC error, `-32601 Method not found` | `test_f3_an_unknown_method_is_refused` |
| **F3b** | A method that is not part of the protocol | A JSON-RPC error, `-32602 Invalid request parameters` | `test_f3b_a_method_outside_the_protocol_is_an_invalid_request` |
| **F4** | A tool that does not exist | A tool error, `isError: true`, `Unknown tool: X` | `test_f4_an_unknown_tool_is_a_tool_error` |
| **F5** | A required argument is missing | A tool error naming the missing argument | `test_f5_missing_arguments_are_reported` |
| **F5b** | An argument is outside the advertised bound | A tool error naming the bound | `test_f5b_arguments_outside_the_advertised_bounds_are_refused` |
| **F5c** | An argument is present but empty | A tool error saying what is needed | `test_f5c_an_empty_text_is_refused` |
| **F10** | The client closes the connection (stdin EOF) | The server exits 0, with no traceback | `test_f10_stdin_eof_ends_the_server_cleanly` |

**F1 and F2 do not produce a JSON-RPC error response, and that is deliberate
on the SDK's part.** A line that cannot be parsed carries no request id, so
there is nothing to answer; the SDK reports it on the log channel as an
error notification and carries on. The test asserts the notification *and*
that the next request is served normally, because "the server said nothing
and kept going" is a different failure from "the server said nothing and
died".

**F3 and F3b are different failures.** A method the protocol defines but the
server does not implement reaches the handler lookup and is answered
`-32601`. A method the protocol does not define fails validation first, and
is answered `-32602`. Both are JSON-RPC errors; the distinction is which
one the request got far enough to deserve.

### Category B — Tool failures (the work fails)

| # | Failure | Expected | Asserted in |
|---|---|---|---|
| **F6** | The model provider is unreachable | A tool error carrying the cause, **no partial verdict**, and the server still serving | `test_f6_a_failing_provider_is_reported_without_a_partial_verdict`, `test_f6b_the_server_survives_a_failing_provider` |
| **F7** | The evidence source is down | The degradation is **visible**: the verdict is `unverified` and the `stop_reason` says why. The interface must not present a shallow run as a settled one | `test_f7_a_degraded_run_is_visible_to_the_client` |
| **F8** | The corpus is not indexed, or is indexed under another embedding model | An empty hit list **with a note** saying so — not an error, and not a silent empty list | `test_f8_an_unindexed_corpus_returns_a_note_not_an_error` |
| **F9** | The investigation store cannot be read | A tool error carrying the cause | `test_f9_a_store_failure_is_reported` |
| **F11** | A tool returns something that does not match its advertised output schema | The result is **refused**, not sent: a tool error, no malformed payload on the wire | `test_f11_an_invalid_output_shape_is_refused` |
| **F12** | A call overruns its deadline | A tool error saying the call was abandoned, and the server still serving | `test_f12_a_call_that_overruns_is_reported`, `test_f12b_the_server_survives_a_timed_out_call` |

**F11 is provoked with a deliberately broken tool.** It stands in for a bug
in our own mapping code, and it goes through the same code path a real bug
would: the SDK validates the result against the tool's `outputSchema` before
it is sent, so a result that breaks the contract never reaches a client.

**F12 abandons the work rather than waiting for it.** The deadline is on the
*client's* wait, not on the run: the client is told at once, and the run
finishes in the background with its result discarded. Because the surface is
read-only, nothing the abandoned run could have written survives it.

### The rule behind the matrix

**Every failure case also asserts that the server survives it.** A server
that dies on a bad request is a worse failure than the one under test, so
each of F1, F2, F6, F12 is followed by another call that must succeed.

---

## Category C — The contract and the boundary

`tests/unit/test_mcp_tools.py` covers the claims the interface makes about
itself.

| # | Claim | Asserted in |
|---|---|---|
| **C1** | A verification returns the verdict, the per-claim assessments, the citations and the evidence | `test_verify_claim_returns_the_verdict_with_its_evidence` |
| **C2** | A verification is never persisted | `test_verify_claim_never_persists` |
| **C3** | `persisted` is *measured* against the store, not asserted | `test_persisted_is_measured_not_assumed` |
| **C4** | A mode outside the allow-list is refused, and the refusal names the permitted modes | `test_verify_claim_refuses_a_mode_outside_the_allow_list` |
| **C5** | An unknown mode is refused, and the refusal lists the accepted modes | `test_verify_claim_refuses_an_unknown_mode` |
| **C6** | Empty text is refused | `test_verify_claim_rejects_empty_text` |
| **C7** | Text over the cap is refused | `test_verify_claim_rejects_text_over_the_cap` |
| **C8** | A configured cap can narrow the ceiling but never raise it | `test_a_configured_cap_can_only_narrow_the_ceiling` |
| **C9** | The toolset clamps its own limits whatever the operator asked for | `ToolsetLimitTests` |
| **C10** | A corpus search returns ranked excerpts with their source metadata | `test_search_corpus_returns_ranked_excerpts` |
| **C11** | Retrieved content is marked untrusted | `test_retrieved_content_is_marked_untrusted` |
| **C12** | An empty search carries a note, so it is distinguishable from a broken one | `test_search_corpus_notes_an_empty_result` |
| **C13** | A stored investigation can be read, and an unknown id is reported | `test_get_investigation_reads_the_store`, `test_get_investigation_reports_an_unknown_id` |
| **C14** | A missing store is reported, not raised | `test_a_missing_store_is_reported_not_raised` |
| **C15** | A mode name that is not a mode is an error at configuration time, not something to drop | `AllowedModeParsingTests` |

---

## Category D — The surface a client sees

`tests/unit/test_mcp_roundtrip.py` walks the interface the way an agent
would.

| # | Property | Asserted in |
|---|---|---|
| **D1** | The handshake names the server and states the read-only boundary | `test_the_handshake_names_the_server_and_its_instructions` |
| **D2** | Exactly the four documented tools are advertised | `test_the_four_tools_are_advertised` |
| **D3** | Every tool is annotated read-only, non-destructive and idempotent | `test_every_tool_declares_itself_read_only` |
| **D4** | The advertised bounds are the documented ones | `test_the_advertised_bounds_match_the_documented_ones` |
| **D5** | Every tool advertises an output schema | `test_every_tool_advertises_an_output_schema` |
| **D6** | A tool call returns structured content | `test_search_corpus_returns_a_structured_result` |
| **D7** | A verification returns a verdict and saves nothing | `test_verify_claim_returns_a_verdict_and_saves_nothing` |
| **D8** | A mode outside the allow-list is refused over the wire | `test_a_mode_outside_the_allow_list_is_refused` |
| **D9** | The corpus register is readable as a resource | `test_the_corpus_register_is_readable_as_a_resource` |
| **D10** | The investigation template is advertised | `test_the_investigation_template_is_advertised` |
| **D11** | The `fact_check` prompt renders | `test_the_fact_check_prompt_renders` |
| **D12** | There is no tool for saving, deleting, consenting or approving | `test_no_tool_offers_a_write` |

---

## How to run it

```bash
for f in tests/unit/test_mcp_*.py; do PYTHONPATH=. .venv/bin/python "$f"; done
```

The suite is stdlib `unittest`, like the rest of the project. The failure and
round-trip files spawn a real server process, so they take a few seconds
each; the contract file is instant.

---

## What this plan does not cover

- **The pipeline's own failure handling.** What the agent does when Tavily is
  down is covered by `docs/testing/tool-test-plan.md` and the pipeline tests.
  F7 asserts only that the interface does not hide the degradation.
- **Concurrency.** The server handles one request at a time over stdio; the
  thread offloading is about not blocking the event loop, not about parallel
  investigations. No test asserts concurrent behaviour.
- **A network deployment.** The server has no listening socket, so there is
  no remote threat model to test here.
