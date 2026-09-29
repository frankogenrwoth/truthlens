# RAG Evaluation Results — TruthLens

**Deliverable:** Run Tests Against RAG Pipeline
**Date:** 2026-09-24
**Pipeline:** `analyze_claim → retrieve_evidence → draft_verdict → finalize`
**Model:** `gemini-3.5-flash-lite` (temp 0.1)
**Embedder:** `gemini-embedding-2` · 3072 dims · top-k = 5
**Corpus:** 231 chunks · 28 unique source documents (28 of 37 registered)
**Evidence file:** `evidence/evaluation/rag-pipeline-v1.0-20260924-131926.json`
**Runner script:** `scripts/evaluate_rag_pipeline.py`

---

## Scorecard

| Metric | Score |
|---|---|
| **Verdict correct** | **11 / 15 — 73%** |
| **Retrieval hit** | **13 / 15 — 87%** |
| **Pipeline errors** | **0 / 15** |
| **Avg duration** | 35.1 s/case |

---

## Full Results Table

| ID | Group | Claim (abbreviated) | Expected | Actual | Conf | Ret | Correct |
|---|---|---|---|---|---|---|---|
| Q1 | A – Supported | School Term I opens 2 Feb 2026 | `supported` | `outdated` | 1.0 | ✅ | ✗ |
| Q2 | A – Supported | Makerere 76th graduation confirmed | `supported` | `supported` | 1.0 | ✅ | ✓ |
| Q3 | A – Supported | UCC fraud toll-free reporting | `supported` | `supported` | 1.0 | ✅ | ✓ |
| Q4 | B – Refuted | Uganda banned TikTok 2025 | `refuted` | `unverified` | 1.0 | ✗ | ✗ |
| Q5 | B – Refuted | Police fake recruitment notice | `refuted` | `refuted` | 1.0 | ✅ | ✓ |
| Q6 | B – Refuted | Presidential daughter Facebook loans | `refuted` | `unverified` | 0.0 | ✗ | ✗ |
| Q7 | C – Outdated | Ebola outbreak currently active | `outdated` | `outdated` | 1.0 | ✅ | ✓ |
| Q8 | C – Outdated | Police not recruiting constables | `outdated` | `refuted` | 0.9 | ✅ | ✗ |
| Q9 | C – Outdated | Makerere Sem II starts 10 Feb | `supported` | `supported` | 0.95 | ✅ | ✓ |
| Q10 | D – Cross-domain | Schools closed for Ebola | `refuted` | `refuted` | 1.0 | ✅ | ✓ |
| Q11 | D – Cross-domain | Student loans open 2026/27 | `supported` | `supported` | 1.0 | ✅ | ✓ |
| Q12 | E – Unverified | Uganda GDP 7% FY 2026/27 | `unverified` | `unverified` | 1.0 | ✅ | ✓ |
| Q13 | E – Unverified | Makerere VC PhD fellowship Oct 2026 | `unverified` | `unverified` | 0.3 | ✅ | ✓ |
| Q14 | F – Edge | Inflation 4.0% Kampala Jan 2026 | `supported` | `supported` | 1.0 | ✅ | ✓ |
| Q15 | F – Edge | Compound 3-domain claim | `supported` | `supported` | 0.9 | ✅ | ✓ |

*Ret = retrieval hit (expected doc in top-5). Conf = model confidence (0–1).*

---

## The 4 Failures — Root Cause

### Q1 · School Term I Date — Verdict: `outdated` (expected `supported`)
**Root cause:** The claim referenced TL-001 (original calendar: 2 Feb). But TL-002
(superseding announcement: 10 Feb, due to elections) was also indexed and retrieved.
The model correctly identified the date conflict and returned `outdated`.
**Assessment:** The pipeline reasoning is **correct**. The failure is a question
design issue — the claim should be worded as "the original calendar set..." to be
unambiguous. The pipeline is not wrong here.

### Q4 · TikTok Ban — Verdict: `unverified` (expected `refuted`)
**Root cause:** TL-022 (Africa Check refutation) is registered in
`Corpus_Source_Register.csv` but has no processed file in `knowledge/processed/`.
It was never indexed. The model correctly returned `unverified` with no evidence.
**Assessment:** Corpus gap. The pipeline behaved correctly — it did not hallucinate
a verdict. **Fix:** Add TL-022 to `knowledge/processed/fact_checks/`.

### Q6 · Facebook Loan Scam — Verdict: `unverified` (expected `refuted`)
**Root cause:** Same issue as Q4. TL-026 (Africa Check refutation) is not in
`knowledge/processed/`.
**Assessment:** Corpus gap. Confidence 0.0 shows the model had nothing to work
with. **Fix:** Add TL-026 to `knowledge/processed/fact_checks/` or
`knowledge/processed/scams_digital_safety/`.

### Q8 · Police Not Recruiting — Verdict: `refuted` (expected `outdated`)
**Root cause:** TL-034 (original denial) and TL-035 (later genuine notice) were
both retrieved. The model weighted TL-035 more heavily because it contains an
active, detailed recruitment notice. Without document publication dates as metadata,
the model cannot infer which document supersedes which.
**Assessment:** Partial pipeline reasoning failure. `refuted` is practically
correct for the current date (the force *is* recruiting now) but misses the
historical nuance. **Fix:** Surface document publication dates in the evidence
context passed to the verdict generator.

---

## Retrieval Quality Observations

**What worked well:**
- Temporal pairs (Q7): both TL-027 and TL-029 retrieved — the Ebola timeline
  resolved correctly to `outdated`
- Cross-domain (Q10): TL-033 (education/health crossover doc) scored highest
  despite being in a niche subfolder — the cross-domain embedding alignment works
- Statistical content (Q14): the 4.0% figure from a PDF-converted infographic
  survived chunking and was retrieved and cited verbatim
- Compound query (Q15): 2 of 3 domains (schools/Ebola + police) surfaced in
  top-5 from a single compound query

**What needs improvement:**
- **Duplicate chunks**: TL-005 and TL-006 are indexed twice (`education/` and
  `processed/education/`) — wastes 2 of 5 retrieval slots with duplicates
- **Corpus gaps**: 9 of 37 registered documents have no processed file
  (TL-014, TL-021, TL-022, TL-023, TL-024, TL-025, TL-026, TL-032, TL-036)
- **No date metadata in verdict context**: verdict generator cannot reason about
  document recency — the published date from `Corpus_Source_Register.csv` is
  not passed through to the evidence context

---

## Retrieval Failures Documented (for "Document 3+ Retrieval Failures" task)

| # | Case | Failure Type | Detail |
|---|---|---|---|
| RF-1 | Q4 (TikTok) | Corpus gap | TL-022 not indexed; unrelated docs retrieved (TL-010, TL-034, TL-011) |
| RF-2 | Q6 (Facebook loans) | Corpus gap | TL-026 not indexed; topically-adjacent scam docs retrieved (TL-034, TL-011) but insufficient |
| RF-3 | Q8 (Police constables) | Temporal reasoning | TL-034 + TL-035 both retrieved; model weighted TL-035 over TL-034 — no date metadata to distinguish |
| RF-4 | Q2 (Makerere graduation) | Duplicate slot waste | TL-005 appeared 4× in top-5 (indexed under 2 paths); TL-006 and TL-025 crowded out |
| RF-5 | Q13 (PhD fellowship) | Nav-bar noise retrieval | TL-006 ×5 in top-5 due to nav-bar link noise mentioning "PhD Fellowship"; model handled correctly |

---

## Verified Against Codebase

All results cross-checked against source code:

- **Pipeline shape** (`src/infrastructure/pipeline/graph.py`): 4-node linear graph
  confirmed; `trace = 4` for every case ✓
- **Retriever** (`src/infrastructure/vector_corpus.py`): cosine similarity,
  `top_k=5`, drift guard checked — index model/dims matched config ✓
- **Verdict categories** (`src/domain/models.py`): `supported`, `refuted`, `mixed`,
  `outdated`, `unverified` — all returned values are valid enum members ✓
- **Corpus index** (`embeddings.db`): 231 chunks, 30 source paths, built with
  `gemini-embedding-2` at 3072 dims — matches `src/config.py` defaults ✓
- **Missing docs** (`knowledge/processed/`): TL-022 and TL-026 absence confirmed
  by directory listing — explains Q4 and Q6 failures ✓
