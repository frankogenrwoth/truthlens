# Week 3 Progress Report — TruthLens

**Group:** BSE4104 Capstone — TruthLens
**Week ending:** Friday 18 September 2026
**Week:** Week 3 — Context Engineering and RAG
**Submitted by:** Frank (Project/Requirements Lead) / Group leader

---

## 1. Work completed against weekly objectives

| Deliverable | Status | Evidence |
|---|---|---|
| 1. Corpus/Source Register | **Done** | `knowledge/corpus/Corpus_Source_Register.csv` + `source_register.md` — 37 approved sources, 12-field provenance (org, URL, date, type, tier, area, RAG role, rationale, relations) |
| 2. RAG architecture diagram | In progress | `docs/architecture/context_diagram.md` done; RAG-specific diagram pending |
| 3. Working RAG pipeline with source grounding | **Done** (code) | LangGraph `analyze_claim → retrieve_evidence → draft_verdict → finalize`; ingestion→chunking→Gemini Embedding 2 indexing into SQLite vector store; deterministic retrieval; evidence returned with source citations; live trace screenshot pending |
| 4. 15-case RAG evaluation results | In progress | `scripts/evaluate_rag.py` (15 Qs: 5 answerable/5 partial/5 unanswerable); results table + 3+ failure analyses pending |
| 5. Week 3 progress report (this document) | **Done** | `docs/weekly-reports/week-3-report.md` |

## 2. Key engineering decisions and rationale

- **Embedding model — Gemini Embedding 2** (`gemini-embedding-2`, 3072 dims): reuses the OpenAI-compatible stack and key of the chat model, free-tier US$0, 100+ languages. Full trade-offs in `docs/requirements/embedding_model_selection_note.md`.
- **CSV register as corpus source of truth:** processed docs carry provenance headers that are stripped before indexing; grounding matches stored embeddings back to register metadata (by filename prefix) so every source is traceable.
- **Deterministic retrieval:** the claim itself is the query (top-k=5), no LLM call in the retrieval path — evidence provenance is always inspectable; no evidence ⇒ verdict falls back to **UNVERIFIED** (safe grounding).
- **Linear LangGraph state graph:** a pure composition of injected nodes, keeping the pipeline testable offline (mock LLM/embedding clients).

## 3. Failures / challenges and response

- **F1 — Corpus coverage gap:** 9 of 37 register sources (fact-check/secondary: TL-014, TL-021–026, TL-032, TL-036) have no local file yet, so ingestion covers the fetched subset only. *Response:* fetch remaining sources, add filenames to the register, re-index.
- **F2 — Stale evaluation target:** `evaluate_rag.py` still queried the old "Sample Uganda facts" placeholder corpus (e.g. "Which river flows through Uganda?" returned no matches). *Root cause:* question set + retriever pointed at deprecated summaries, not the approved corpus. *Response:* rewrite the 15 questions against approved docs and re-run against the indexed vector store.
- **F3 — Embedding-space migration trap:** `gemini-embedding-001` and `-2` vectors are incompatible; documented and all vectors re-embedded with Embedding 2 to avoid silent mismatches.

## 4. Evidence links

**GitHub (https://github.com/frankogenrwoth/truthlens):** `4243a52` SQLite vector store · `d2f326d` Gemini Embedding 2 client · `7674d91` IndexCorpusUseCase + provenance · `163b392`/`5a639cd` chunking · `b9da033` LangGraph pipeline · `732cc83` retrieval from `embeddings.db` · `afab846` source grounding in evaluations · `09bef7a` index grounded from CSV register · `5e33f0d` corpus metadata.
**ClickUp (workspace BSE4104 Capstone - TruthLens, https://app.clickup.com/1200440000000617):** Week 3 tasks *Corpus Assembly*, *RAG Pipeline*, *RAG Evaluation*, *Week 3 Report* — assigned owners, due 14–18 Sep, linked to artefacts.
**Artefacts:** `knowledge/corpus/`, `docs/requirements/embedding_model_selection_note.md`, `src/infrastructure/pipeline/*`, `docs/evaluation/`.

## 5. Individual contribution summary

| Member | Task owned | Evidence |
|---|---|---|
| **Frank** (Project/Requirements + AI Engineering) | Corpus register + provenance; markdown view; embedding model decision; indexing/grounding from register | `d2f326d`, `7674d91`, `09bef7a`, `5e33f0d` |
| **Saul** (Application/Integration + QA/Security) | Corpus downloads/conversions; chunker; LangGraph retrieval wiring; source grounding in output | `163b392`, `5a639cd`, `b9da033`, `732cc83`, `afab846` |
| **Dorcus** (DevOps/Documentation) | Fetch/convert scripts; ClickUp board/web-setup; evidence links | `29ed4ac`, `54f5431`, `062dd06` |

## 6. Plan for Week 4 (Tools & Function Calling)

- **Saul:** complete the 15-case RAG evaluation + retrieval-failure write-up; add live trace screenshot.
- **Frank:** finalise the RAG architecture diagram; fix F1 (fetch remaining sources, re-index).
- **All:** define ≥2 tools (e.g. approved web search, fact-check source lookup) with schemas, authorization and failure behaviour; add human approval before higher-impact actions; update architecture diagram.