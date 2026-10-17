# Workflow/session state lifecycle (Task 23)

The executable schema is `InvestigationState` in
`src/infrastructure/pipeline/nodes.py`. It is a `TypedDict(total=False)`:
optional keys are not automatically populated with nulls or defaults.
The adapter starts each investigation with `text`, `claim`, and `mode`,
and a fresh UUID `thread_id` in LangGraph configuration. The thread ID is
distinct from the completed investigation's ID.

Nodes return partial state updates. `steps`, `trace`, and `claim_verdicts`
use additive reducers so parallel claim tasks retain each other's results.
The combiner's `claim_verdicts=[]` is an empty delta, not a reset. Shared
claim results remain available in checkpoints; the completed aggregate
contains copies with reader-facing explanations. The aggregate's
`steps_taken` excludes the final storage side effect.

Claim tasks recover extracted entity metadata from shared `sub_claims`
using their fan-out claim ID. Their reconstructed claims keep those entities
through verdict aggregation and existing SQLite serialization. No extra
model call is needed. `analysis` is optional legacy/caller-supplied data;
the multi-claim pipeline populates `sub_claims` and `claim_verdicts` instead.
Absent analysis becomes `Investigation.analysis=None`; supplied analysis
passes through unchanged.

## Short-term checkpoint memory

`build_checkpointer()` creates an `InMemorySaver` with the domain serializer
allowlist. It retains state between graph steps and approval interrupts
within one process. Separate threads isolate sessions. It is not durable
across process exit and has no automatic expiry policy.

| Session condition | Checkpoint handling |
|---|---|
| Adapter run reaches END | Capture the completed investigation, then call `delete_thread` for that run only. This also applies to declined storage or a handled storage failure. |
| Approval is pending | Retain all checkpoints; resume with the same saver and `thread_id`. Do not treat an empty `snapshot.next` alone as completion: pending interrupts must also be checked. |
| Driver reaches its interaction limit, loses its terminal, or is interrupted | Preserve state and exception type. The exception note identifies the thread; `adapter.abandoned_session_ids` lists stopped driver sessions. |
| Caller decides a stopped session will never resume | Call `adapter.abandon_session(thread_id)`. It deletes that thread's checkpoints, writes and blobs. Active adapter runs and caller-owned/unknown IDs are rejected by returning false; repeated disposal is harmless. |
| Checkpoint deletion fails | Propagate the failure and retain the stopped session ID so explicit disposal can be retried. |

Stopped sessions are not expired automatically: an elapsed timeout is not
permission to destroy a pending approval. The caller must explicitly decide
to discard them. For lower-level recovery, use the matching compiled graph,
saver and configuration with `Command(resume=...)`; after completion call
`abandon_session` to release a thread retained by a stopped adapter driver.
Do not discard a thread concurrently with lower-level resumption of that
same thread; wait for that caller to stop first.
Direct graph/helper callers own their checkpoint lifecycle; the helper
does not delete caller-owned threads. Session IDs are process-local, not
credentials for a public remote-resumption API.

The interaction limit counts answer/resume rounds. A workflow completing on
its last allowed round returns successfully; only a still-pending question
after the limit raises. A workflow needing no questions can finish with a
zero-round budget.

These checkpoints are separate from persistent completed-investigation
storage and the later Previous Investigation Case History Memory feature.
Session disposal does not change historical retrieval, reuse consent,
retention, tombstones, or stored investigation records.

Regression coverage: `tests/unit/test_session_state.py`, alongside the
existing pipeline, approval, and interaction suites. The new suite uses
offline model fixtures, temporary SQLite files, and disables historical
case retrieval. It also checks two simultaneously active threads, explicit
abandonment, resumption, cleanup failure/retry, and all retrieval modes.
