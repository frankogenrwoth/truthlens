# AI Engineering Log — Dorcus Mukyala Nandy

**Project:** BSE4104 Capstone — TruthLens
**Role:** QA / Security Lead
**Period:** Week 1 – Week 7 (September – October 2026)

---

## Declaration

I used AI assistance (Kiro IDE, powered by a large language model) throughout
this project. This log declares every material use of AI, what I verified
myself, and what decisions I made independently. All work submitted under my
name was read, checked, and approved by me before committing.

---

## AI Tools Used

| Tool | Purpose |
|---|---|
| Kiro IDE (LLM assistant) | Code reading, document drafting, test design, result analysis |
| Gemini API (via pipeline) | Running the live TruthLens pipeline for evaluation |
| Tavily API (via pipeline) | Web search evidence in grounded-mode pipeline runs |

---

## Week-by-Week AI Use Log

### Week 1 — Requirements

- AI helped draft the Week 1 progress report from the project charter and
  requirements documents I supplied.
- AI did not write the AI Boundary Matrix, User Stories, or Corpus Source
  Register — those were written by Frank and Saul and shared with the team.
- I read all three documents, verified their content against the project
  charter, and committed them to the repository.
- **Decision made by me:** which files to commit, folder structure, commit
  message wording.

### Week 3 — RAG Evaluation

- AI helped design the structure and categories for the 15 test questions.
- I wrote the specific claim text for each question based on real documents
  in the corpus (TL-001 through TL-037) that I had read.
- AI wrote the evaluation runner script (`scripts/evaluate_rag_pipeline.py`).
- I ran the script, read every result, and verified the 4 failures were
  correctly diagnosed.
- **Decision made by me:** which claims to use, which expected verdicts to
  assign, and whether each failure was a pipeline bug or a corpus gap.

### Week 4 — Tool Testing

- AI wrote the tool test script (`scripts/test_tools.py`).
- I ran all 6 tests, read the output, and confirmed that T02's SSL failure
  was a dev-machine issue not a code defect (verified by running a direct
  `requests.post` call).
- AI drafted the tool catalogue document from the source code.
- I read `tool_gateway.py`, `permissions.py`, and `search_client.py` to
  verify the catalogue was accurate before committing.
- **Decision made by me:** whether to document T02 as a failure or a known
  environment issue.

### Week 5 — Agent Execution Traces

- I ran all three pipeline commands in my terminal myself:
  `python -m src --mode corpus-only ...`, `--mode grounded ...` (×2).
- AI helped save the outputs as structured JSON trace files and wrote the
  trace documentation.
- I read the raw JSON outputs and verified the verdict, confidence,
  step count, and evidence citations were correct before approving the files.
- **Decision made by me:** which claims to use for the 3 traces and which
  run to use as the failure/recovery case.

### Week 6 — State Management

- AI read the codebase (`investigation_store.py`, `checkpointer.py`,
  `approval.py`) and drafted the state model document and ASCII diagram.
- I read the source files and the document to verify the state keys,
  persistence schema, and diagram matched the actual implementation.
- **Decision made by me:** what level of detail to include in the diagram.

### Week 7 — Observability & Logging

- AI wrote the `observability.py` module based on the existing logger
  patterns in `nodes.py`.
- I read the module and verified the 4 functions matched the 4 ClickUp
  subtasks, the field names were sensible, and the sample trace was
  realistic.
- AI wrote the observability documentation.
- I read and approved it before committing.
- **Decision made by me:** which log fields to include, whether to use
  named loggers vs a single logger.

---

## What I Verified Independently

- Every pipeline run was executed on my own machine against the live
  Gemini API — not simulated.
- Every commit was staged and pushed by me from my terminal.
- Every ClickUp task was marked done by me after confirming the evidence
  link was correct.
- I read every source file referenced in documents I committed.
- I identified the corpus gaps (TL-022, TL-026 missing from
  `knowledge/processed/`) by running a directory listing myself.

---

## What AI Did Not Do

- AI did not make any git commits on my behalf.
- AI did not access the GitHub repository directly.
- AI did not approve or merge any pull requests.
- AI did not mark any ClickUp tasks as done.
- AI did not run any terminal commands — all commands were run by me.
