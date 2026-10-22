# TruthLens — Testing and Trace Evidence Index

**Compiled by:** Dorcus (QA/Security Lead)
**Date:** 2026-10-01
**Purpose:** Organises all testing and trace-capture work completed across
Weeks 3–7 into one reference document, as requested. Links directly to
evidence files in the repo.

---

## Summary

| Week | Task | Evidence File | Result |
|---|---|---|---|
| 3 | 15 RAG evaluation test questions | `docs/evaluation/rag-evaluation-questions.md` | 15 questions designed |
| 3 | RAG pipeline test run | `evidence/evaluation/rag-pipeline-v1.0-20260924-131926.json` | 11/15 correct (73%) |
| 3 | RAG evaluation table | `docs/evaluation/week3-rag-evaluation-table.md` | Full results + failure analysis |
| 4 | Tool test runner | `scripts/test_tools.py` | 5/6 passed |i 
| 4 | Tool test results | `docs/evaluation/week4-tool-testing.md` | Pass/fail table, 6 scenarios |
| 4 | Tool test evidence | `evidence/evaluation/tool-testing-v1.0-20260930-234005.json` | Raw JSON |
| 5 | Trace 1 — successful workflow | `evidence/traces/trace-01-corpus-only-president-term-20261001.json` | SUPPORTED 1.0, 4 steps |
| 5 | Trace 2 — second successful workflow | `evidence/traces/trace-02-grounded-president-term-20261001.json` | SUPPORTED 1.0, 5 steps |
| 5 | Trace 3 — failure/recovery case | `evidence/traces/trace-03-grounded-fifa-failure-recovery-20261001.json` | UNVERIFIED 0.0, recovery |
| 5 | Trace documentation | `docs/evaluation/week5-agent-execution-traces.md` | Node-by-node narration |
| 7 | Observability logging module | `src/infrastructure/observability.py` | 4 log channels implemented |
| 7 | Sample observability trace | `evidence/traces/sample-observability-trace-20261001.jsonl` | 11-line JSONL trace |
| 7 | Observability documentation | `docs/evaluation/week7-observability-logging.md` | Field schemas + examples |

---

## Week 3 — RAG Pipeline Evaluation

**15 test questions** designed across 6 categories:
- Group A: Supported (baseline sanity) — Q1, Q2, Q3
- Group B: Refuted (misinformation) — Q4, Q5, Q6
- Group C: Outdated/temporal pairs — Q7, Q8, Q9
- Group D: Cross-domain retrieval — Q10, Q11
- Group E: Out-of-corpus (UNVERIFIED discipline) — Q12, Q13
- Group F: Edge cases — Q14, Q15

**Pipeline run results:** 11/15 correct (73%), 13/15 retrieval hit (87%), 0 errors.

**4 documented retrieval failures:**
- RF-1: TL-022 not indexed — TikTok ban claim returned UNVERIFIED
- RF-2: TL-026 not indexed — Facebook loan scam returned UNVERIFIED
- RF-3: Temporal ordering — TL-035 outweighed TL-034, returned REFUTED instead of OUTDATED
- RF-4: Duplicate index paths — TL-005 occupied 4/5 retrieval slots

Evidence files:
- `docs/evaluation/rag-evaluation-questions.md`
- `docs/evaluation/rag-evaluation-results.md`
- `docs/evaluation/week3-rag-evaluation-table.md`
- `evidence/evaluation/rag-pipeline-v1.0-20260924-131926.json`

---

## Week 4 — Tool Testing

**6 test scenarios** covering all required Tool Testing subtasks (Task 17):

| ID | Scenario | Result |
|---|---|---|
| T01 | Corpus search happy path | PASS |
| T02 | Web search happy path | FAIL (Windows SSL cert — not a code bug) |
| T03 | Empty/missing query parameter | PASS |
| T04 | Unauthorized tool call (wrong mode) | PASS |
| T05 | Unavailable service (MockSearchClient) | PASS |
| T06 | Corpus unavailable (missing index file) | PASS |

Evidence files:
- `scripts/test_tools.py`
- `docs/evaluation/week4-tool-testing.md`
- `evidence/evaluation/tool-testing-v1.0-20260930-234005.json`

---

## Week 5 — Agent Execution Traces

**3 execution traces** captured from live pipeline runs:

**Trace 1 — Successful workflow (`corpus-only` mode)**
- Claim: *"The President of Uganda is elected for a five-year term."*
- Verdict: SUPPORTED, confidence 1.0
- Steps: 4 (analyze_claim → retrieve_evidence → draft_verdict → finalize)
- Evidence: Constitution TL-021, Article 105(1), score 0.8798
- File: `evidence/traces/trace-01-corpus-only-president-term-20261001.json`

**Trace 2 — Second successful workflow (`grounded` mode)**
- Claim: *"The President of Uganda is elected for a five-year term."*
- Verdict: SUPPORTED, confidence 1.0
- Steps: 5 (adds web_search node — 5 Tavily results including Wikipedia + Xinhua 2026)
- File: `evidence/traces/trace-02-grounded-president-term-20261001.json`

**Trace 3 — Failure/recovery case (`grounded` mode)**
- Claim: *"Uganda won the 2026 FIFA World Cup."*
- Verdict: UNVERIFIED, confidence 0.0
- Failure: Corpus returned irrelevant Constitution chunks (score 0.68). Web search failed (SSL).
- Recovery: Pipeline did not crash. Model correctly returned UNVERIFIED — no hallucination.
- File: `evidence/traces/trace-03-grounded-fifa-failure-recovery-20261001.json`

Documentation: `docs/evaluation/week5-agent-execution-traces.md`

---

## Week 7 — Observability Logging

**4 logging channels** implemented in `src/infrastructure/observability.py`:

| Channel | Function | Logger |
|---|---|---|
| Model call logging | `log_model_call()` | `truthlens.model` |
| Retrieval logging | `log_retrieval()` | `truthlens.retrieval` |
| Tool call logging | `log_tool_call()` | `truthlens.tool` |
| Agent trace logging | `log_agent_trace()` | `truthlens.trace` |

**Sample trace output:** `evidence/traces/sample-observability-trace-20261001.jsonl`
— 11-line JSONL trace from a live corpus-only run showing all 4 channels.

Documentation: `docs/evaluation/week7-observability-logging.md`

---

## Evidence Folder Structure

```
evidence/
  evaluation/
    claim-analyzer-v1.0-20260912-090904.json   ← Week 2 prompt eval
    rag-pipeline-v1.0-20260924-131926.json     ← Week 3 pipeline run
    tool-testing-v1.0-20260930-234005.json     ← Week 4 tool tests
  traces/
    trace-01-corpus-only-president-term-20261001.json    ← Week 5
    trace-02-grounded-president-term-20261001.json       ← Week 5
    trace-03-grounded-fifa-failure-recovery-20261001.json ← Week 5
    sample-observability-trace-20261001.jsonl            ← Week 7
  screenshots/
    pipeline-run-corpus-only.txt    ← corpus-only mode, SUPPORTED verdict
    pipeline-run-grounded.txt       ← grounded mode, UNVERIFIED verdict
    pipeline-run-unverified.txt     ← grounded mode, FIFA World Cup, UNVERIFIED
  demo/          ← (empty — demo artefacts pending)
```
