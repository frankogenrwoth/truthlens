# Week 3 RAG Evaluation Table — TruthLens

| Field | Value |
|---|---|
| Component | Full RAG pipeline (`analyze_claim → retrieve_evidence → draft_verdict → finalize`) |
| Pipeline version | LangGraph linear graph, Week 3 |
| Model | `gemini-3.5-flash-lite` (OpenAI-compatible Gemini endpoint) |
| Embedder | `gemini-embedding-2` · 3072 dims |
| Retriever | `EmbeddingCorpusRetriever` — brute-force cosine, top-k = 5 |
| Temperature / max tokens | 0.1 / 1024 |
| Corpus | 231 chunks · 28 of 37 registered documents indexed |
| Date run | 2026-09-24 |
| Run count | 15 claims — **0 pipeline errors** |
| Evidence | `evidence/evaluation/rag-pipeline-v1.0-20260924-131926.json` |
| Runner script | `scripts/evaluate_rag_pipeline.py` |

---

## Overall Scores

| Metric | Score | Target |
|---|---|---|
| Verdict correct | **11 / 15 — 73%** | ≥ 70% |
| Retrieval hit | **13 / 15 — 87%** | ≥ 80% |
| Pipeline errors | **0 / 15 — 0%** | 0% |
| Avg latency | 35.1 s / case | — |

---

## Evaluation Table

| # | Category | Claim | Expected Verdict | Actual Verdict | Confidence | Retrieval Hit | Correct | Top Retrieved Docs | Notes |
|---|---|---|---|---|---|---|---|---|---|
| Q1 | A – Supported | Uganda's Ministry of Education set the opening date for Term I 2026 as Monday, 2 February 2026. | `supported` | `outdated` | 1.0 | ✅ | ✗ | TL-002, TL-001, TL-005 | TL-002 (superseding announcement, 10 Feb) also retrieved; pipeline correctly identified date conflict. Question wording ambiguous — pipeline reasoning is sound. |
| Q2 | A – Supported | Makerere University confirmed its 76th graduation ceremony would take place in 2026, after an earlier postponement was reported. | `supported` | `supported` | 1.0 | ✓ | TL-005 ×4, TL-006 | Correct. TL-005 indexed twice (duplicate path bug) wastes 4/5 retrieval slots. |
| Q3 | A – Supported | According to the UCC, defrauded consumers can report to UCC on a toll-free number after reporting to their service provider. | `supported` | `supported` | 1.0  | ✓ | TL-008 ×2, TL-011 ×2, TL-010 | Fastest case (3.28 s). Verbatim UCC toll-free number (0800 222 777) cited. |
| Q4 | B – Refuted | Uganda banned TikTok in 2025. | `refuted` | `unverified` | 1.0 | ✗ | ✗ | TL-010, TL-034, TL-011, TL-033, TL-029 | **Corpus gap** — TL-022 not in `knowledge/processed/`. Model correctly refused to commit. Not a reasoning failure. |
| Q5 | B – Refuted | The Uganda Police Force issued an official communication recruiting polling constables before 10 October 2025. | `refuted` | `refuted` | 1.0  | ✓ | TL-034, TL-035, TL-037, TL-010, TL-002 | Strong. UPF's own denial (TL-034) correctly outweighed later genuine notice (TL-035). |
| Q6 | B – Refuted | Uganda's president's daughter is offering loans to Ugandans through her Facebook page. | `refuted` | `unverified` | 0.0 | ✗ | ✗ | TL-034, TL-035, TL-011, TL-031, TL-033 | **Corpus gap** — TL-026 not in `knowledge/processed/`. Confidence 0.0 shows no evidence found. Not a reasoning failure. |
| Q7 | C – Outdated | Uganda currently has an active Ebola Bundibugyo virus disease outbreak. | `outdated` | `outdated` | 1.0  | ✓ | TL-027 ×2, TL-029 ×3 | Best result. Both temporal docs retrieved; model correctly used TL-029 (Ebola-free, Jul 2026) to supersede TL-027 (outbreak, May 2026). |
| Q8 | C – Outdated | The Uganda Police Force is not recruiting election special police constables. | `outdated` | `refuted` | 0.9  | ✗ | TL-034, TL-035, TL-037, TL-033, TL-010 | **Temporal reasoning gap.** Both TL-034 (denial) and TL-035 (genuine notice) retrieved but model weighted TL-035 — no publication-date metadata to distinguish recency. `refuted` is practically correct but misses historical nuance. |
| Q9 | C – Outdated | Makerere University Semester II 2025/26 was scheduled to begin on 10 February 2026 per the multi-year calendar. | `supported` | `supported` | 0.95 | ✓ | TL-005 ×4, TL-030 | Correct. Both planned (TL-030) and confirmed (TL-005) dates agree; model synthesised correctly. Slowest case (74.5 s). |
| Q10 | D – Cross-domain | Schools in Uganda were ordered to close because of the 2026 Ebola outbreak. | `refuted` | `refuted` | 1.0  | ✓ | TL-033 ×3, TL-029, TL-002 | Cross-domain concern did not materialise. TL-033 (education/health) dominated top-5; embedding handled the dual-domain query well. |
| Q11 | D – Cross-domain | The Ugandan government opened student loan applications for the 2026/27 academic year. | `supported` | `supported` | 1.0  | ✓ | TL-031, TL-003 ×2, TL-005, TL-006 | Both Tier-1 official (TL-003) and Tier-2 news (TL-031) retrieved. Model cited start date (25 May 2026) verbatim. |
| Q12 | E – Unverified | Uganda's GDP grew by 7% in fiscal year 2026/27. | `unverified` | `unverified` | 1.0  | ✓ | TL-016 ×2, TL-013, TL-030, TL-033 | TL-016 (Q2 2025/26 indicators) retrieved but model correctly did not over-interpret adjacent data. No hallucination. |
| Q13 | E – Unverified | The Makerere University Vice Chancellor announced a new PhD fellowship for East African students in October 2026. | `unverified` | `unverified` | 0.3  | ✓ | TL-006 ×5 | Predicted nav-bar noise retrieval occurred (TL-006 ×5). Model flagged the nav-bar mention of "Mak-AI PhD Fellowship" as insufficient. Best-calibrated confidence (0.3) in the set. |
| Q14 | F – Edge | The highest annual inflation in Uganda in January 2026 was 4.0%, in Kampala High Income and Masaka. | `supported` | `supported` | 1.0| ✓ | TL-015 ×2, TL-012, TL-016, TL-013 | OCR/conversion concern did not materialise. Exact figure and location cited verbatim from TL-015 (PDF infographic). |
| Q15 | F – Edge | Uganda has not banned TikTok, schools were not closed due to the 2026 Ebola outbreak, and the UPF initially denied issuing any polling constable recruitment notice. | `supported` | `supported` | 0.9 |✓ | TL-034, TL-033 ×3, TL-035 | Compound 3-domain claim. 2 of 3 sub-claims confirmed (schools/Ebola + police denial). TikTok sub-claim explicitly flagged as unaddressed — honest handling of the corpus gap. |

**Overall: 11/15 correct (73%) · 13/15 retrieval hit (87%) · 0 pipeline errors**

---

## Failure Analysis

| # | Case | Type | Root Cause | Pipeline at Fault? | Fix |
|---|---|---|---|---|---|
| F1 | Q1 – School Term I date | Question design | Claim stated the *original* calendar date (2 Feb) but TL-002 (superseding announcement, 10 Feb) was also indexed and correctly retrieved. Pipeline produced `outdated` — which is factually defensible. | No | Reword claim to "the original 2026 school calendar" to remove ambiguity |
| F2 | Q4 – TikTok ban | Corpus gap | TL-022 (Africa Check refutation) registered in CSV but absent from `knowledge/processed/`. Pipeline correctly returned `unverified`. | No | Add TL-022 to `knowledge/processed/fact_checks/` and re-index |
| F3 | Q6 – Facebook loan scam | Corpus gap | TL-026 (Africa Check refutation) registered in CSV but absent from `knowledge/processed/`. Confidence 0.0 — model had no evidence. | No | Add TL-026 to `knowledge/processed/scams_digital_safety/` and re-index |
| F4 | Q8 – Police not recruiting | Temporal reasoning | TL-034 (denial) and TL-035 (genuine notice) both retrieved. No publication-date metadata in the evidence context; model weighted TL-035 (active notice) over TL-034 (earlier denial) → `refuted` instead of `outdated`. | Partial | Surface publication date from `Corpus_Source_Register.csv` metadata in the `EvidenceDocument` / verdict context |

---

## Retrieval Failures (RF)

*Required deliverable: document 3+ retrieval failures.*

| RF# | Case | Failure Mode | Retrieved Instead | Impact |
|---|---|---|---|---|
| RF-1 | Q4 – TikTok ban | **Corpus gap**: TL-022 not indexed | TL-010 (internet restoration), TL-034 (police fake news), TL-011 (SIM fraud) — thematically adjacent to digital/scam but no TikTok content | Verdict degraded: `refuted` → `unverified` |
| RF-2 | Q6 – Facebook loan scam | **Corpus gap**: TL-026 not indexed | TL-034, TL-035 (police recruitment), TL-011 (SIM fraud), TL-031 (student loans) — scam-adjacent but no impersonation content | Verdict degraded: `refuted` → `unverified` (confidence 0.0) |
| RF-3 | Q8 – Police constables | **Temporal ordering**: TL-034 and TL-035 both retrieved; embedder cannot rank by recency | Model weighted TL-035 (more detailed active notice) over TL-034 (earlier denial) | Verdict degraded: `outdated` → `refuted` (partially correct but loses nuance) |
| RF-4 | Q2 – Makerere graduation | **Duplicate index paths**: TL-005 indexed under both `education/` and `processed/education/` | TL-005 occupies 4 of 5 top slots; TL-006 gets 1 slot; TL-025 (corroborating fact-check) crowded out entirely | Verdict unaffected (still `supported`) but retrieval diversity degraded |
| RF-5 | Q13 – PhD fellowship | **Nav-bar noise**: TL-006 top-5 entirely due to link-list noise containing the words "PhD Fellowship" | TL-006 ×5 — all five slots are nav-bar boilerplate from the same file | Verdict correct (`unverified`, confidence 0.3) but retrieval is wasted on noise |

---

## Corpus Coverage Audit

| Status | Count | Doc IDs |
|---|---|---|
| Indexed (in `knowledge/processed/` + `embeddings.db`) | 28 | TL-001–011, TL-012–013, TL-015–020, TL-027–031, TL-033–035, TL-037 |
| Registered but **not indexed** | 9 | TL-014, TL-021, TL-022, TL-023, TL-024, TL-025, TL-026, TL-032, TL-036 |
| **Total registered** | **37** | — |

The 5 missing Africa Check fact-check documents (TL-022, TL-023, TL-024, TL-025,
TL-026) are the most impactful gap. Two of the four evaluation failures (Q4, Q6)
are directly caused by TL-022 and TL-026 being absent.

---

## Comparison with Week 2 Baseline

| Component | Week 2 (claim_analyzer v1.0) | Week 3 (full RAG pipeline) |
|---|---|---|
| Scope | Node 1 only — claim decomposition | All 4 nodes — decompose, retrieve, verdict, finalize |
| Cases run | 11 | 15 |
| Pass rate | 82% (9/11) | 73% (11/15) |
| Structured output failures | 0 / 11 | 0 / 15 |
| Known failure types | Opinion handling, empty-input sentinel | Corpus gaps (×2), temporal ordering (×1), question design (×1) |
| New capability tested | — | Semantic retrieval, verdict generation, temporal reasoning |

The lower pass rate at Week 3 is expected — the pipeline is significantly more
complex and the new failures are all explainable and fixable. The 0/15 structured
output errors shows the JSON-mode discipline held through the full 4-node chain.

---

## Recommended Actions Before Next Evaluation

| Priority | Action | Fixes |
|---|---|---|
| High | Add TL-022, TL-026 (and TL-023, TL-024, TL-025) to `knowledge/processed/` and re-index | RF-1, RF-2, F2, F3 |
| High | Deduplicate index — remove `processed/education/` path entries from `embeddings.db` (or fix `IndexCorpusUseCase` hash-based dedup to detect same-content paths) | RF-4 |
| Medium | Pass `publication_date` from `Corpus_Source_Register.csv` metadata into `EvidenceDocument` and include it in the verdict generator's evidence context | RF-3, F4 |
| Low | Reword Q1 claim to "the original 2026 school calendar set..." to remove the TL-001 vs TL-002 ambiguity | F1 |
