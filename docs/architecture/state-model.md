# TruthLens State Management — Week 6

**Deliverable:** State Management (Task 23)
**Date:** 2026-10-01
**Owner:** Dorcus (Application/Integration Lead)

---

## Overview

TruthLens manages two kinds of state:

- **Workflow state** — the data that flows through the LangGraph pipeline
  within a single investigation run (in-memory, scoped to one run)
- **Session state** — completed investigations persisted to SQLite so they
  can be retrieved after the run finishes

A third, lighter form of state — **checkpoint state** — enables the pipeline
to suspend mid-run when it needs human approval, then resume from exactly
where it stopped.

---

## 1. Workflow / Session State

### What state is tracked

The pipeline threads a shared `InvestigationState` TypedDict through every
node. Each node reads what it needs and writes back only the keys it owns.

| Key | Type | Written by | Purpose |
|---|---|---|---|
| `claim` | `str` | Caller | The raw claim text submitted by the user |
| `mode` | `RetrievalMode` | Caller | Which tools are authorised (`grounded`, `corpus-only`, `ungrounded`) |
| `text_evidence` | `TextEvidence` | `text_evidence` node | Full document text for long-form inputs |
| `sub_claims` | `list[SubClaim]` | `extract_claims` node | Atomic claims decomposed from the input |
| `claim_verdicts` | `list[ClaimVerdict]` | `analyze_claim` nodes (fan-out) | Per-claim verdict + evidence, one per sub-claim |
| `verdict` | `Verdict` | `combine_verdicts` node | Final combined verdict across all sub-claims |
| `investigation` | `Investigation` | `save_verdict` node | Completed investigation aggregate |
| `steps` | `int` | Every node (additive) | Total pipeline steps taken |
| `trace` | `list[dict]` | Every node (additive) | Ordered list of node names executed |

Keys with **additive reducers** (`steps`, `trace`, `claim_verdicts`) use
`operator.add` so parallel fan-out tasks can each append their own values
without overwriting each other — without this, four concurrent claim tasks
would each overwrite the others' verdicts.

**Source:** `src/infrastructure/pipeline/nodes.py` — `InvestigationState`

---

### When state updates

State updates happen at every node transition. LangGraph merges the partial
dict each node returns back into the shared state. The sequence for a
`grounded` mode run is:

```
START
  │
  ▼
text_evidence       writes: text_evidence, steps, trace
  │
  ▼
extract_claims      writes: sub_claims, steps, trace
                    returns: Send(analyze_claim) × N  ← fan-out
  │
  ├──────────────────────────────────────┐
  ▼                                      ▼
analyze_claim (claim 1)          analyze_claim (claim N)
  writes: claim_verdicts,          writes: claim_verdicts,
          steps, trace                     steps, trace
  │                                      │
  └──────────────────┬───────────────────┘
                     ▼
               combine_verdicts    writes: verdict, investigation,
                                           steps, trace
                     │
                     ▼
               save_verdict        writes: investigation, steps, trace
               (side effect —      ← suspends here for human approval
                human approval)
                     │
                     ▼
                    END
```

---

### State persistence

When `save_verdict` completes (after human approval), the `Investigation`
aggregate is written to SQLite via `SqliteInvestigationStore`.

**Database:** `data/truthlens.db` (path from `Settings.sqlite_path`)
**Table:** `investigations`
**Schema fields:**

| Column | Type | Description |
|---|---|---|
| `record_id` | TEXT PRIMARY KEY | Investigation id |
| `claim_text` | TEXT | Original claim |
| `mode` | TEXT | `grounded` / `corpus-only` / `ungrounded` |
| `status` | TEXT | `completed` / `failed` |
| `steps_taken` | INTEGER | Total pipeline steps |
| `created_at` | TEXT | ISO timestamp |
| `completed_at` | TEXT | ISO timestamp |
| `analysis_json` | TEXT | Serialised `ClaimAnalysis` |
| `verdict_json` | TEXT | Serialised `Verdict` |
| `evidence_json` | TEXT | Serialised `list[EvidenceDocument]` |
| `sub_claims_json` | TEXT | Serialised `list[SubClaim]` |
| `claim_verdicts_json` | TEXT | Serialised `list[ClaimVerdict]` |
| `stored_at` | TEXT | ISO timestamp of the save operation |

Writes are committed immediately. Re-saving the same `record_id` upserts
rather than duplicating — an approved re-run replaces the earlier snapshot.

**Source:** `src/infrastructure/investigation_store.py` —
`SqliteInvestigationStore`

---

### State cleanup

Workflow state is held in memory by LangGraph's `InMemorySaver` checkpointer
and is automatically released when the run completes or the process exits.
There is no explicit cleanup step for in-run state.

Persisted investigation records in `data/truthlens.db` are retained
indefinitely. No retention or deletion policy is currently enforced — this
is documented as a Week 6 limitation for future implementation.

**Source:** `src/infrastructure/checkpointer.py` — `build_checkpointer()`

---

## 2. Checkpoint State

### Purpose

The `save_verdict` node suspends the run using LangGraph's `interrupt()`
to request human approval before writing to the database. Suspension
requires a checkpointer — without one, the graph cannot pause and resume.

### Implementation

`build_checkpointer()` returns an `InMemorySaver` configured with a
`JsonPlusSerializer` that allowlists all domain types the pipeline state
carries (`ClaimAnalysis`, `Verdict`, `EvidenceDocument`, etc.). Without the
allowlist, LangGraph would emit deserialization warnings and eventually fail
as it tightens its serialization defaults.

```
run starts
    │
    ▼
checkpointer saves state at each node boundary
    │
    ▼
save_verdict suspends (interrupt())
    │
    ▼
human is prompted: "Approve saving this investigation? [Y/n]"
    │
    ├── Yes → checkpointer restores state → save_verdict resumes → writes to DB
    └── No  → investigation not saved → run ends cleanly
```

The checkpointer is in-memory and scoped to the process. A durable
checkpointer (e.g. `SqliteSaver`) can be substituted in
`src/infrastructure/checkpointer.py` when paused runs must survive a
process restart.

**Source:** `src/infrastructure/checkpointer.py`,
`src/infrastructure/approval.py`

---

## 3. Human Approval Gate

The `save_verdict` node is the only side-effecting step in the pipeline.
Before writing to the database, `require_approval()` asks the operator
for explicit consent through `UserInteractionPort`.

| Path | Behaviour |
|---|---|
| Interactive (CLI / human present) | Run suspends via `interrupt()`, user types Y/N, run resumes |
| Non-interactive (API / unattended) | `auto=True` applied, `default_approved=True` assumed, write proceeds, flagged in trace |
| Consent refused | Write skipped, run ends cleanly, no exception |
| Prompt retries exhausted (3 attempts) | Write refused, run ends cleanly |
| Interaction layer crashes | Write refused (never assumed on error) |

**Source:** `src/infrastructure/approval.py` — `require_approval()`

---

## 4. State Model Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│                        WORKFLOW STATE                               │
│                    (InvestigationState)                             │
│                     in-memory, one run                              │
│                                                                     │
│  claim ──────────────────────────────────────────────────────────► │
│  mode  ──────────────────────────────────────────────────────────► │
│                                                                     │
│  START                                                              │
│    │                                                                │
│    ▼                                                                │
│  [text_evidence] ──writes──► text_evidence                         │
│    │                                                                │
│    ▼                                                                │
│  [extract_claims] ──writes──► sub_claims                           │
│    │                                                                │
│    │  Send × N (fan-out, parallel)                                 │
│    ├──────────────────────────────────────┐                        │
│    ▼                                      ▼                        │
│  [analyze_claim]                [analyze_claim]                    │
│  writes: claim_verdicts         writes: claim_verdicts             │
│          steps, trace                   steps, trace               │
│    │                                      │                        │
│    └──────────────┬───────────────────────┘                        │
│                   │  (join — all claims done)                      │
│                   ▼                                                 │
│          [combine_verdicts] ──writes──► verdict, investigation     │
│                   │                                                 │
│                   ▼                                                 │
│          [save_verdict]                                             │
│                   │                                                 │
│         ┌─────────┴──────────┐                                     │
│         │  interrupt() call  │                                     │
│         └─────────┬──────────┘                                     │
│                   │                                                 │
│    ┌──────────────▼──────────────────────┐                         │
│    │         CHECKPOINT STATE            │                         │
│    │      (InMemorySaver)                │                         │
│    │  saves full InvestigationState      │                         │
│    │  at suspension point                │                         │
│    └──────────────┬──────────────────────┘                         │
│                   │                                                 │
│         Human prompted: Approve? [Y/n]                             │
│                   │                                                 │
│         ┌─────────┴────────────┐                                   │
│    Yes  │                      │  No / timeout                     │
│         ▼                      ▼                                   │
│    resume from             end cleanly                             │
│    checkpoint              no write                                │
│         │                                                          │
│         ▼                                                          │
│    ┌────────────────────────────────────┐                          │
│    │        SESSION STATE               │                          │
│    │   (SqliteInvestigationStore)       │                          │
│    │   data/truthlens.db                │                          │
│    │   table: investigations            │                          │
│    │   upsert on record_id              │                          │
│    │   retained indefinitely            │                          │
│    └────────────────────────────────────┘                          │
│                   │                                                 │
│                  END                                                │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 5. Source File Index

| File | Role |
|---|---|
| `src/infrastructure/pipeline/nodes.py` | `InvestigationState` TypedDict — all workflow state keys and reducers |
| `src/infrastructure/pipeline/graph.py` | Graph shape — fan-out, join, interrupt point |
| `src/infrastructure/investigation_store.py` | `SqliteInvestigationStore` — session state persistence |
| `src/infrastructure/checkpointer.py` | `build_checkpointer()` — in-memory checkpoint for interrupt/resume |
| `src/infrastructure/approval.py` | `require_approval()` — human approval gate |
| `src/domain/interaction.py` | `Question`, `Answer`, `ParseResult` — interaction domain models |
| `src/domain/models.py` | `Investigation`, `InvestigationState`, all domain dataclasses |
| `src/config.py` | `Settings.sqlite_path` — database path configuration |
