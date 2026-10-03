# BSE4104 WEEK 3 PROGRESS REPORT

**TRUTHLENS — AI-NATIVE & AGENTIC ENGINEERING CAPSTONE PROJECT**
**WEEK ENDING: 18 SEPTEMBER 2026**
**GROUP NAME: GROUP L EVENING**
**WEEK FOCUS: Context Engineering and RAG**

| NAME | REGISTRATION NUMBER |
|---|---|
| OGENRWOTH JIM FRANK | 23/U/16562/PS |
| SABUNYO SAUL | 23/U/17172/PS |
| MUKYALA DORCUS NANDY | 23/U/11911/EVE |

---

## 1. Work Completed Against Week 3 Objectives

Week 3 focused on context engineering and RAG. In accordance with the project brief, the team moved
TruthLens from a system that answered from model memory alone to one that answers from a
controlled, traceable knowledge source. The work covered corpus assembly and provenance,
ingestion/chunking/indexing/retrieval, source grounding in the response, a 15-case evaluation
set, and documentation of retrieval and grounding failures.

**Corpus and Source Register.** An approved register of public Ugandan sources was built with
twelve provenance fields per source — source organisation, URL, publication date, document type,
credibility tier, corpus area, RAG role, and selection rationale. Thirty-seven sources were
registered; twenty-eight of them had a processed local file and were ingested. The register is
the single source of truth for provenance.

**Ingestion, chunking, indexing and retrieval.** A corpus indexing pipeline reads each source
document, strips its metadata header, chunks the body on legal heading structure, embeds the
chunks with Gemini Embedding 2 at 3072 dimensions, and writes them with their vectors to a SQLite
store. 231 chunks were produced. Retrieval embeds the query with the same embedder used at index
time and ranks chunks by cosine similarity, returning the top five with full source metadata
attached.

**Source grounding.** Retrieved evidence carries its source title, organisation, URL, tier and
RAG role, and these are surfaced in both the response and the evaluation output. Every answer can
be traced to an approved document. Where no supporting evidence is found, the pipeline returns
**UNVERIFIED** rather than asserting a verdict.

**15-case RAG evaluation.** A question set was built across six groups: answerable, refuted,
outdated, cross-domain, unanswerable and edge cases. Results: **11 of 15 verdicts correct (73%)**,
**13 of 15 retrieval hits (87%)**, **0 pipeline errors**, averaging 35.1 seconds per case against a
live model. The evidence file is retained in the repository.

**Documented retrieval and grounding failures.** Five retrieval failures were documented with root
cause, exceeding the brief's requirement for at least three: two corpus-coverage gaps, one temporal
reasoning failure, one duplicate-chunk slot-waste failure, and one navigation-noise retrieval.

**Delivery timing — recorded openly.** The Week 3 body of work was executed across **19–24
September** rather than inside the 14–18 September window. ClickUp tasks were opened and tracked
against Week 3, but the Git history shows the work landing 22–24 September. The deliverables are
complete; the schedule slipped by roughly one week. The group is recording this rather than
restating the dates, because the commit history is part of the submitted evidence and the
discrepancy is discoverable from it.

**RAG architecture diagram — not complete.** The system context diagram covering trust boundaries
and data flows was completed in Week 1. A dedicated RAG architecture diagram showing ingestion,
chunking, embedding, indexing, retrieval and grounding has **not** been produced and remains
outstanding. This is tracked into Week 4.

| Brief deliverable | Status |
|---|---|
| Corpus / Source Register | Complete |
| RAG architecture diagram | **Outstanding** (context diagram done; RAG-specific diagram pending) |
| Working RAG pipeline with source grounding | Complete |
| 15-case RAG evaluation results | Complete |
| Week 3 progress report | Complete (this document) |

## 2. Key Engineering Decisions and Rationale

**Deterministic retrieval, not model-directed retrieval.** The claim itself is used as the query
and no model call is made in the retrieval path. This keeps evidence provenance inspectable at
every point — the group can always show which chunk produced which piece of evidence. It also
means the retriever is testable offline, without an API key.

**Fail to no-evidence, not to a verdict.** When retrieval finds nothing, the pipeline returns
**UNVERIFIED** with no confidence score instead of falling back on model knowledge. This is the
single most important safety property in the system: the absence of evidence must never be
converted into an assertion.

**CSV register as the source of truth for provenance.** Processed documents carry a metadata
header that is stripped before chunking and embedding. Grounding resolves an embedding back to its
register entry by filename, so a retrieved chunk can always be traced to an approved, dated,
tiered source. Storing provenance separately from the text keeps it out of the embedding while
keeping it available for citation.

**Gemini Embedding 2 at 3072 dimensions.** Selected because it reuses the same endpoint, key and
OpenAI-compatible stack as the chat model already chosen in Week 2, sits on the free tier, and
covers 100+ languages. Full trade-offs are recorded in the embedding model selection note.

**Linear LangGraph state graph.** The pipeline is a pure composition of injected nodes with no
hidden state, which keeps it runnable with mock model and embedding clients and therefore
testable in CI without credentials.

**Corpus-only scope for legal claims.** The corpus is authoritative legal text and public
reporting. It supports factual citation of what a law says; it does not interpret law or offer
legal advice. This boundary was chosen to keep the system out of legal-advice territory.

## 3. Failures / Challenges and Current Response

**Failure 1 — Two refutations unanswerable because the source was never ingested (Q4, Q6).**
The TikTok ban and the Facebook loan scam questions both expected **refuted**, and both returned
**unverified**. Root cause: the two Africa Check refutations are registered in the source register
but had no processed local file, so they were never indexed. *Assessment:* the pipeline behaved
correctly — it declined to assert a verdict it could not support, which is the designed
behaviour. *Response:* ingest the two missing documents, add their filenames to the register and
re-index. Tracked into Week 4.

**Failure 2 — Temporal reasoning failure from missing date metadata (Q8).**
"Police are not recruiting constables" expected **outdated** and returned **refuted**. Both the
original denial and the later genuine recruitment notice were retrieved, and the model weighted
the active notice more heavily because it was more detailed. The publication dates needed to
determine which document supersedes which exist in the register but were not passed into the
verdict context. *Response:* surface publication date as evidence metadata so the verdict step can
reason about recency. This is a genuine pipeline defect, not a corpus problem.

**Failure 3 — Ambiguous question design (Q1).**
"School Term I opens 2 February 2026" expected **supported** and returned **outdated**, because
both the original calendar and a superseding announcement were indexed. *Assessment:* the pipeline
reasoning was correct and the question was ambiguous. *Response:* reword to "the original calendar
set…". Recorded as a test-design lesson rather than a system defect.

**Failure 4 — Duplicate chunks consuming retrieval slots.**
One education document was indexed under two paths and appeared four times in a top-five result,
crowding out two other relevant documents. A second document was retrieved five times in one case
because of navigation-bar link noise. *Response:* de-duplicate at ingestion by document identity so
each source can occupy at most one slot.

**Failure 5 — Corpus coverage gap.** Nine of the thirty-seven registered sources had no processed
file, so ingestion covered a subset of the approved register. *Response:* fetch the outstanding
sources, register their filenames, and re-index.

**Challenge — Embedding-space incompatibility.** Vectors from the first embedding model and the
selected model are not comparable, and a mixed store would produce silently meaningless similarity
scores. *Response:* documented, and all vectors re-embedded with a single model. A drift guard now
refuses to search a store whose recorded model and dimensions do not match the active embedder.

**Challenge — Schedule slippage.** As recorded in section 1, the Week 3 work landed 19–24
September. *Response:* Week 4 scope has been reduced to close the outstanding RAG architecture
diagram and the two missing corpus sources alongside the tools work, and the group has moved to
smaller, individually assigned tasks with interim checkpoints.

## 4. Individual Contribution Summary

| Team Member | Week 3 Task Owned | Output / Contribution | Evidence |
|---|---|---|---|
| **Ogenrwoth Jim Frank** | Corpus register and provenance model; embedding model selection; indexing pipeline; SQLite vector store; LangGraph pipeline assembly; source grounding in evaluation output | Register with 12-field provenance, embedding selection note, `IndexCorpusUseCase`, vector store, pipeline wiring, CSV-register grounding | `d2f326d`, `4243a52`, `7674d91`, `09bef7a`, `b9da033`, `afab846`, `7b9514c` |
| **Sabunyo Saul** | Chunking logic; corpus download, conversion and OCR fallback; retrieval wiring into the container; chunk index and heading metadata preservation | Heading-aware chunker, fetcher/conversion scripts, retrieval service wiring, metadata fix | `163b392`, `5a639cd`, `da1ed60`, `0540f42`, `9ebb379`, `2128716` |
| **Mukyala Dorcus Nandy** | 15-case RAG evaluation; pipeline run; results table and failure write-up; embedding store artefact | `scripts/evaluate_rag_pipeline.py`, 15 questions, results table, four root-cause analyses, five documented retrieval failures, `embeddings.db` | `d327127`, `ec32caf` |

All artefact evidence is uploaded to the ClickUp board and mirrored in the project Google Drive
folder.

## 5. Repository and ClickUp Evidence

| Evidence Item | Link / Reference |
|---|---|
| GitHub repository | https://github.com/frankogenrwoth/truthlens |
| ClickUp project board | https://sharing.clickup.com/1200440000000617/t/h/123tcvwd54x/KSAFYP6K05ZVD5U |
| Corpus / source register | `knowledge/corpus/Corpus_Source_Register.csv`, `source_register.md` |
| Embedding model selection note | `docs/requirements/embedding_model_selection_note.md` |
| RAG pipeline code | `src/infrastructure/pipeline/`, `src/infrastructure/vector_corpus.py`, `src/utils/chunking.py` |
| 15 evaluation questions | `docs/evaluation/rag-evaluation-questions.md` |
| Results and failure analysis | `docs/evaluation/rag-evaluation-results.md`, `docs/evaluation/week3-rag-evaluation-table.md` |
| Raw evaluation evidence | `evidence/evaluation/rag-pipeline-v1.0-20260924-131926.json` |
| Key commits (22–24 Sep) | `4243a52` vector store · `d2f326d` embedding client · `163b392`/`5a639cd` chunking · `7674d91` indexing use case · `b9da033` LangGraph pipeline · `732cc83` vector retrieval · `afab846` source grounding · `d327127` RAG evaluation · PRs #2, #3, #7, #15 |

## 6. Plan for Week 4

The Week 4 plan follows the project brief's progression from RAG to tools and function calling.

- **Saul:** complete the 15-case RAG evaluation and retrieval-failure write-up; add the live
  retrieval trace screenshot; ingest the two missing refutation sources and re-index.
- **Frank:** produce the outstanding RAG architecture diagram; surface publication dates as
  evidence metadata to fix the temporal reasoning failure; add de-duplication at ingestion.
- **Dorcus:** de-duplicate the index and re-run the 15-case evaluation against the corrected
  corpus to confirm the two corpus-gap failures clear; update ClickUp evidence links.
- **All:** define at least two tools with explicit input schema, output schema, authorization and
  failure behaviour; ensure at least one tool performs a low-risk side effect; add human approval
  before any higher-impact action; test missing parameters, unauthorized requests, unavailable
  services and unexpected tool responses; update the architecture diagram.
