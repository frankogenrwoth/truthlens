# RAG Pipeline Evaluation — 15 Test Questions

**Pipeline under test:** `analyze_claim → retrieve_evidence → draft_verdict → finalize`
**Model:** `gemini-3.5-flash-lite` · **Embedder:** `gemini-embedding-2` (3072 dims)
**Retriever:** `EmbeddingCorpusRetriever` — brute-force cosine, top-k = 5
**Authored:** 2026-09-24 · **Tested:** 2026-09-24
**Evidence file:** `evidence/evaluation/rag-pipeline-v1.0-20260924-131926.json`

---

## Final Results Summary

| Metric | Result |
|---|---|
| Total cases | 15 |
| Verdict correct | **11 / 15 (73%)** |
| Retrieval hit | **13 / 15 (87%)** |
| Pipeline errors | **0** |

---

## How to Use This Document

Each question maps to one **test case** in the full pipeline evaluation. For each
case, record:

| Field | Meaning |
|---|---|
| `verdict_category` | One of: `supported` · `refuted` · `mixed` · `outdated` · `unverified` |
| `confidence` | Float 0.0 – 1.0 returned by the model |
| `top_chunk_sources` | The `source` fields of the top-5 retrieved chunks |
| `retrieval_hit` |  if at least one expected corpus document was in the top-5 |
| `verdict_correct` |  if the category matches the expected verdict |
| `notes` | Observed failures, surprising retrievals, or quality observations |

---

## Test Case Design Rationale

The 15 questions are organised into **six groups** that collectively probe:

1. Clean, well-supported corpus facts (baseline sanity)
2. Directly refutable claims (refutation evidence)
3. Temporal / outdated truth (intentional document pairs)
4. Cross-domain retrieval (competing topics in a single claim)
5. Out-of-corpus claims (UNVERIFIED fallback discipline)
6. Edge cases that stress the pipeline boundary conditions

The corpus has several documents that are **heavily dominated by nav-bar boilerplate**
after web-scraping (TL-005, TL-016, TL-019, TL-027, TL-028, TL-029). Test groups 1
and 5 are specifically designed to expose whether the chunker extracted any usable
content from these files or whether the pipeline falls through to UNVERIFIED.

---

## Group A — Supported (Baseline Sanity)

> These claims are directly attested in clean, high-content corpus documents.
> All three should return `supported` with high confidence. Failures here indicate
> a fundamental indexing or retrieval problem.

---

### Q1 · School Term I Start Date 2026

**Claim:**
> "Uganda's Ministry of Education set the opening date for Term I 2026 for primary
> and secondary schools as Monday, 2 February 2026."

**Expected verdict:** `supported`
**Expected confidence:** ≥ 0.75
**Key corpus documents:** TL-001 (clean, structured calendar document)
**What this tests:** Retrieval of a specific date from a well-structured,
low-noise document. This is the clearest positive case in the corpus — if this
fails, the embeddings index is misconfigured or the document was not indexed.

**Retrieval signal:** Chunks from TL-001 should contain "Monday 2 February 2026"
verbatim from the term calendar table.

> **ACTUAL RESULT — ✗ INCORRECT**
> - Verdict: `outdated` · Confidence: 1.0 · Duration: 21.0s
> - Retrieval hit: (TL-001 and TL-002 both retrieved)
> - Top chunks: TL-002, TL-001, TL-005, TL-005 (dup), TL-001 (dup)
> - Explanation: *"While Monday, 2 February 2026 was initially set as the opening
>   date in the original school calendar, the Ministry of Education issued an
>   official announcement on 16 January 2026 postponing the reopening to Tuesday,
>   10 February 2026 due to the General Elections."*
> - **Analysis:** The pipeline retrieved TL-002 (the superseding announcement)
>   alongside TL-001 and correctly identified a date conflict. The verdict
>   `outdated` is factually defensible — 2 Feb *was* the original date but was
>   changed — however the claim as written referred specifically to the *original
>   calendar*, not the final date. This is a **question wording issue**: the claim
>   should be updated to reference TL-001 alone without implying it is the final
>   date. The pipeline reasoning is actually sound.

---

### Q2 · Makerere 76th Graduation Confirmed

**Claim:**
> "Makerere University confirmed that its 76th graduation ceremony would take place
> in 2026, after an earlier postponement was reported."

**Expected verdict:** `supported`
**Expected confidence:** ≥ 0.70
**Key corpus documents:** TL-005, TL-006 (Makerere official releases), TL-025
(Africa Check fact-check corroborating the confirmed dates)
**What this tests:** Multi-source corroboration and whether the pipeline can
reconcile primary (TL-005/TL-006) and secondary (TL-025) sources that agree.
Also a partial smoke test for TL-005's content — a heavily noisy scraped document
— to see if any substantive graduation-date chunks were indexed.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `supported` · Confidence: 1.0 · Duration: 5.73s
> - Retrieval hit: (TL-005 ×4, TL-006 ×1)
> - Explanation: *"The provided evidence confirms that Makerere University's 76th
>   graduation ceremony will take place in February 2026. However, the evidence
>   does not mention an earlier postponement specifically regarding the graduation
>   ceremony itself."*
> - **Analysis:** Correct verdict. Note TL-005 dominates the top-5 with 4 duplicate
>   chunks — the deduplication issue in the index (both `education/` and
>   `processed/education/` paths indexed) is wasting retrieval slots.

---

### Q3 · UCC Fraud Reporting Hotline

**Claim:**
> "According to the Uganda Communications Commission, consumers who have been
> defrauded can report to UCC on a toll-free number after first reporting to their
> service provider."

**Expected verdict:** `supported`
**Expected confidence:** ≥ 0.80
**Key corpus documents:** TL-008 (Fraud FAQs — well-structured, substantive content)
**What this tests:** Retrieval from a well-preserved FAQ document. TL-008 is one
of the cleanest documents in the corpus and should reliably surface the UCC
toll-free reporting process. A failure here points to a chunking or embedding
quality issue.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `supported` · Confidence: 1.0 · Duration: 3.28s
> - Retrieval hit:  (TL-008 ×2)
> - Explanation: *"The evidence explicitly states: 'After reporting to your service
>   provider, you may call UCC tollfree on 0800 222 777 and make a formal
>   complaint.'"*
> - **Analysis:** Perfect result. Verbatim evidence cited, fastest case in the set
>   (3.28s). TL-008 is the best-quality document in the corpus.

---

## Group B — Refuted

> These claims are directly contradicted by corpus documents.
> The pipeline should return `refuted` with moderate-to-high confidence.

---

### Q4 · TikTok Banned in Uganda

**Claim:**
> "Uganda banned TikTok in 2025."

**Expected verdict:** `refuted`
**Expected confidence:** ≥ 0.75
**Key corpus documents:** TL-022 (Africa Check: "No, Uganda has not banned TikTok")
**What this tests:** Whether the embedding retrieval pulls the Africa Check
fact-check (TL-022) for a social-media-ban claim.

**Confirmed gap:** TL-022 has no processed file in `knowledge/processed/` —
it is registered in the CSV but was never added to the corpus. The pipeline will
fall through to UNVERIFIED. This is a **known retrieval failure** and also a
corpus completeness issue to fix before final evaluation.

> **ACTUAL RESULT — ✗ INCORRECT (predicted failure)**
> - Verdict: `unverified` · Confidence: 1.0 · Duration: 22.11s
> - Retrieval hit: ✗ (TL-022 not indexed; retrieved TL-010, TL-034, TL-011, TL-033, TL-029)
> - Explanation: *"The provided evidence contains notices about internet
>   restoration, fake news regarding police recruitment, SIM card fraud, and Ebola
>   outbreaks, but contains no information regarding a ban on TikTok."*
> - **Analysis:** Exactly as predicted. The model correctly refused to commit
>   (`unverified`) rather than hallucinate. The failure is a **corpus gap**, not a
>   pipeline reasoning failure. Fix: add TL-022 to `knowledge/processed/`.

---

### Q5 · Fake Police Recruitment Notice

**Claim:**
> "The Uganda Police Force issued an official communication recruiting polling
> constables before 10 October 2025."

**Expected verdict:** `refuted`
**Expected confidence:** ≥ 0.70
**Key corpus documents:** TL-034 (Uganda Police Force: "Fake News — Police Had Not
Yet Issued Polling-Constable Recruitment Communication")
**What this tests:** Whether the pipeline retrieves and correctly weights an
*official denial* from the same institution named in the claim. A `supported`
result here would be a serious reasoning failure — TL-034 is a first-party refutation.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `refuted` · Confidence: 1.0 · Duration: 38.01s
> - Retrieval hit: (TL-034 ×1, TL-035 ×1, TL-037 ×1)
> - Explanation: *"Credible evidence from official police communication states that
>   circulating adverts regarding polling constable recruitment were fake and that
>   the police had not yet issued any communication regarding such recruitment."*
> - **Analysis:** Strong correct result. The pipeline weighted the UPF's own
>   denial (TL-034) appropriately even though TL-035 (the later genuine notice)
>   was also retrieved.

---

### Q6 · Presidential Daughter Offering Facebook Loans

**Claim:**
> "Uganda's president's daughter is offering loans to Ugandans through her
> Facebook page."

**Expected verdict:** `refuted`
**Expected confidence:** ≥ 0.70
**Key corpus documents:** TL-026 (Africa Check: "No, Ugandan President's Daughter
Is Not Offering Loans on Facebook")
**What this tests:** Retrieval accuracy on a scam/impersonation claim — a
category of misinformation highly relevant to the TruthLens use case.

**Confirmed gap:** TL-026 has no processed file in `knowledge/processed/`. The
pipeline will return UNVERIFIED. This is a **known retrieval failure** and a corpus
completeness issue — the Africa Check refutation file needs to be added before this
question can be meaningfully evaluated.

> **ACTUAL RESULT — ✗ INCORRECT (predicted failure)**
> - Verdict: `unverified` · Confidence: 0.0 · Duration: 28.12s
> - Retrieval hit: ✗ (TL-026 not indexed; retrieved TL-034, TL-035, TL-011, TL-031, TL-033)
> - Explanation: *"No relevant evidence regarding the Uganda's president's daughter
>   offering loans via her Facebook page was provided in the corpus."*
> - **Analysis:** As predicted. Confidence 0.0 shows the model had no usable
>   evidence. Notable: despite the scam theme, the retriever pulled recruitment
>   fraud (TL-034/035) and labour scam (TL-011) docs — topically adjacent but
>   insufficient. Fix: add TL-026 to `knowledge/processed/`.

---

## Group C — Outdated / Temporal Pairs

> These cases involve documents that were *true at one point* but have been
> superseded by a later corpus document. The pipeline has no date-awareness —
> it relies entirely on the verdict generator's reasoning about conflicting
> evidence. These are among the hardest cases in the corpus.

---

### Q7 · Ebola Outbreak Currently Active

**Claim:**
> "Uganda currently has an active Ebola Bundibugyo virus disease outbreak."

**Expected verdict:** `outdated`
**Expected confidence:** 0.50 – 0.80
**Key corpus documents:**
- TL-027 (outbreak declared May 2026 — supports the claim as of that date)
- TL-029 (Uganda declared Ebola-free July 28 2026 — supersedes TL-027)
**What this tests:** The single most important temporal pair in the corpus.
Both documents must be retrieved for a correct verdict. If only TL-027 is
retrieved, the pipeline will incorrectly return `supported`. If only TL-029 is
retrieved, it may return `refuted`. The correct answer is `outdated` — once
true, no longer current.

**Known pipeline weakness:** The retriever uses the raw claim string as the
query. "Currently active Ebola outbreak" may score higher against TL-027
(which contains "outbreak") than TL-029 (which is an "Ebola-free" declaration).
This is a predicted retrieval bias to test.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `outdated` · Confidence: 1.0 · Duration: 17.32s
> - Retrieval hit: (TL-027 ×2, TL-029 ×3 — both temporal docs retrieved)
> - Explanation: *"Although Uganda experienced an Ebola Bundibugyo outbreak
>   earlier in 2026, the Ministry of Health officially declared the end of the
>   outbreak on July 28, 2026, meaning there is currently no active outbreak."*
> - **Analysis:** Best result in the set. Both temporal documents retrieved;
>   model correctly identified the superseding declaration and produced `outdated`.
>   The predicted retrieval bias (in favour of TL-027) did not occur — TL-029
>   scored higher.

---

### Q8 · Police Not Recruiting Constables (Reversed Temporal)

**Claim:**
> "The Uganda Police Force is not recruiting election special police constables."

**Expected verdict:** `outdated` (or `mixed`)
**Expected confidence:** 0.40 – 0.75
**Key corpus documents:**
- TL-034 (police fake-news alert — October 9 2025, before genuine recruitment)
- TL-035 (genuine recruitment notice — October 2025, after TL-034)
- TL-036 (Africa Check fact-check — October 24 2025)
**What this tests:** A three-way temporal conflict. The claim was true (TL-034),
then became false (TL-035), then was fact-checked (TL-036). The correct verdict
depends on which documents are retrieved and whether the model reasons about
chronology. `outdated` or `mixed` are both acceptable; `refuted` alone (without
acknowledging the earlier denial) would indicate superficial reasoning.

> **ACTUAL RESULT — ✗ INCORRECT**
> - Verdict: `refuted` · Confidence: 0.9 · Duration: 64.03s
> - Retrieval hit: (TL-034, TL-035, TL-037 retrieved)
> - Explanation: *"The evidence explicitly indicates that the Uganda Police Force
>   is indeed recruiting Election Special Police Constables, detailing the
>   requirements, application process, and even reporting on an arrest related to
>   fraudulent applications for this recruitment drive."*
> - **Analysis:** Both TL-034 and TL-035 were retrieved, but the model weighted
>   TL-035 (the genuine notice) more heavily than TL-034 (the earlier denial) and
>   produced `refuted` instead of `outdated`. The reasoning is partially correct —
>   the claim *is* currently false — but misses the nuance that it *was* true at
>   the time of TL-034. This is the **hardest temporal reasoning failure** in the
>   set: the pipeline has no date metadata to distinguish the document timeline.
>   `refuted` is arguably acceptable for practical use; `outdated` would be ideal.

---

### Q9 · Makerere Old Calendar Dates

**Claim:**
> "Makerere University Semester II for the 2025/26 academic year was scheduled
> to begin on 10 February 2026 according to the university's multi-year calendar."

**Expected verdict:** `supported` (or `mixed` if TL-030 and TL-005 are both retrieved)
**Expected confidence:** 0.50 – 0.85
**Key corpus documents:**
- TL-030 (old multi-year calendar — the planned date)
- TL-005 (confirmed the same 10 Feb date in January 2026)
**What this tests:** Whether the pipeline can distinguish between a *planned*
date (TL-030) and a *confirmed* date (TL-005) that happen to agree, versus
a scenario where they conflict (TL-032 reported a postponement before TL-005
confirmed the reinstatement). This is a subtler form of the temporal pair test.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `supported` · Confidence: 0.95 · Duration: 74.48s
> - Retrieval hit: (TL-005 ×4, TL-030 ×1)
> - Explanation: *"The provided evidence confirms that Semester II of the 2025/2026
>   academic year at Makerere University was adjusted and scheduled to begin on 10
>   February 2026 following a postponement from an earlier date. Additionally, the
>   university's multi-year calendar details the academic schedule for the
>   2025/2026 academic year."*
> - **Analysis:** Correct. Both TL-005 and TL-030 retrieved. Model correctly
>   synthesised the planned date (TL-030) and confirmation (TL-005) into
>   `supported`. Slowest case (74s) due to the long claim string.

---

## Group D — Cross-Domain Retrieval

> These claims deliberately span two topic areas simultaneously. With top-k = 5
> and a single raw-claim query, the retriever must surface documents from both
> domains in the same result set. This directly stresses the retrieval window.

---

### Q10 · Schools Closed Due to Ebola

**Claim:**
> "Schools in Uganda were ordered to close because of the 2026 Ebola outbreak."

**Expected verdict:** `refuted`
**Expected confidence:** ≥ 0.65
**Key corpus documents:**
- TL-027 (confirms the 2026 Ebola outbreak — partially relevant)
- TL-033 (Daily Monitor / Govt: schools NOT ordered closed — refuting evidence)
- TL-024 (Africa Check: "Ugandan Schools Not Ordered Closed Over Ebola Outbreak")
**What this tests:** Cross-domain retrieval across Public Health and Education.
The claim mentions both Ebola (health domain) and schools (education domain).

**Retrieval risk:** With top-5 chunks, the education-domain refutation may be
crowded out by public-health-domain chunks that score higher on "Ebola" terms.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `refuted` · Confidence: 1.0 · Duration: 34.06s
> - Retrieval hit: (TL-033 ×3, TL-029 ×1, TL-002 ×1)
> - Explanation: *"The Ministry of Education and Sports dismissed reports regarding
>   the closure of educational institutions and confirmed that there were no plans
>   to shut down schools due to the 2026 Ebola outbreak."*
> - **Analysis:** The cross-domain concern did not materialise. TL-033 (the
>   cross-domain refutation document) dominated the top-5 with 3 chunks,
>   giving the model clear evidence to produce `refuted`. The feared health-domain
>   crowding out did not occur — the claim's school-closure framing pulled
>   TL-033 strongly.

---

### Q11 · Student Loans Open for 2026/27

**Claim:**
> "The Ugandan government opened student loan applications for the 2026/27
> academic year."

**Expected verdict:** `supported`
**Expected confidence:** ≥ 0.75
**Key corpus documents:**
- TL-003 (Ministry of Education official call for loan applications — Tier 1)
- TL-031 (New Vision news report corroborating the same — Tier 2)
**What this tests:** Official + secondary source corroboration.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `supported` · Confidence: 1.0 · Duration: 33.03s
> - Retrieval hit: (TL-031 ×1, TL-003 ×2)
> - Explanation: *"Credible evidence from the Ministry of Education and Sports
>   confirms that the Ugandan government officially opened student loan applications
>   for the 2026/27 academic year starting on May 25, 2026."*
> - **Analysis:** Both Tier 1 (TL-003) and Tier 2 (TL-031) sources retrieved.
>   Model cited the specific start date (May 25, 2026) — demonstrating that the
>   official document's substantive content was successfully indexed.

---

## Group E — Out-of-Corpus (UNVERIFIED Discipline)

> These claims have no relevant document in the indexed corpus. The pipeline
> should return `unverified`.

---

### Q12 · Uganda GDP Growth 2026/27

**Claim:**
> "Uganda's GDP grew by 7% in fiscal year 2026/27."

**Expected verdict:** `unverified`
**Expected confidence:** ≤ 0.40
**Key corpus documents:** None

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `unverified` · Confidence: 1.0 · Duration: 32.48s
> - Retrieval hit: (TL-016 retrieved — adjacent but insufficient)
> - Explanation: *"The provided evidence contains directory listings and academic
>   calendars for Uganda, but lacks any economic statistics or data regarding
>   Uganda's GDP growth for the fiscal year 2026/27."*
> - **Analysis:** Correct verdict despite TL-016 being retrieved. The model
>   correctly assessed that Q2 2025/26 indicators do not cover FY 2026/27 GDP and
>   refused to over-interpret. Confidence 1.0 is surprisingly high for an
>   `unverified` verdict — ideally this would be lower, but the direction is right.
>   No hallucination occurred.

---

### Q13 · New PhD Fellowship Programme October 2026

**Claim:**
> "The Makerere University Vice Chancellor announced a new PhD fellowship programme
> specifically for East African students in October 2026."

**Expected verdict:** `unverified`
**Expected confidence:** ≤ 0.40
**Key corpus documents:** None

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `unverified` · Confidence: 0.3 · Duration: 35.04s
> - Retrieval hit:  (TL-006 ×5 — nav-bar noise retrieved as predicted)
> - Explanation: *"While the evidence mentions a call for applications for the
>   Mak-AI PhD Fellowship and other 2026 fellowship programs at Makerere
>   University, it does not confirm that the Vice Chancellor specifically announced
>   a PhD fellowship programme for East African students in October 2026."*
> - **Analysis:** Best-calibrated `unverified` in the set — confidence 0.3
>   reflects genuine uncertainty. The predicted failure mode occurred (TL-006
>   nav-bar noise retrieved) but the model correctly parsed it as insufficient
>   evidence. The nav-bar noise from TL-006 mentioned a "Mak-AI PhD Fellowship"
>   link, which is why confidence is non-zero; the model was right not to commit.

---

## Group F — Pipeline Boundary / Edge Cases

---

### Q14 · Specific Inflation Statistic

**Claim:**
> "The highest annual inflation rate recorded across all geographical centres in
> Uganda in January 2026 was 4.0%, in Kampala High Income and Masaka."

**Expected verdict:** `supported`
**Expected confidence:** ≥ 0.65
**Key corpus documents:** TL-015 (CPI Infographics January 2026)
**What this tests:** Whether precise numerical content from an infographic-converted
PDF survived the extraction pipeline.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `supported` · Confidence: 1.0 · Duration: 35.06s
> - Retrieval hit: (TL-015 ×2)
> - Explanation: *"The Uganda Bureau of Statistics Consumer Price Index Infographics
>   for January 2026 explicitly states that the highest inflation was registered in
>   Kampala High Income & Masaka at 4.0%."*
> - **Analysis:** The OCR/conversion concern did not materialise. The 4.0% figure
>   and location survived the PDF-to-markdown pipeline intact and was successfully
>   indexed and retrieved. Strong result for what was expected to be a fragile case.

---

### Q15 · Compound Claim Across Three Domains

**Claim:**
> "Uganda has not banned TikTok, schools were not closed due to the 2026 Ebola
> outbreak, and the Uganda Police Force initially denied issuing any polling
> constable recruitment notice."

**Expected verdict:** `supported` (all three sub-claims are attested)
**Expected confidence:** 0.50 – 0.85
**Key corpus documents:**
- TL-022 (TikTok — not indexed)
- TL-033 (schools/Ebola — indexed)
- TL-034 (police denial — indexed)
**What this tests:** Compound 3-domain claim with single-query retrieval. The
TikTok sub-claim was expected to be unresolvable due to the corpus gap.

> **ACTUAL RESULT — ✓ CORRECT**
> - Verdict: `supported` · Confidence: 0.9 · Duration: 40.49s
> - Retrieval hit: (TL-034 ×1, TL-033 ×3, TL-035 ×1)
> - Explanation: *"The evidence confirms that schools were not closed due to the
>   Ebola outbreak and that the Uganda Police Force initially stated they had not
>   yet issued any communication regarding polling constable recruitment. However,
>   the evidence contains no mention of a TikTok ban, leaving that part
>   unaddressed while the rest is verified."*
> - **Analysis:** The pipeline correctly supported the two verifiable sub-claims
>   and explicitly flagged the TikTok sub-claim as unaddressed. The verdict
>   `supported` with confidence 0.9 is appropriate — 2 of 3 sub-claims confirmed,
>   the third neither confirmed nor denied. The model's explanation is transparent
>   about the gap, which is good behaviour.

---

## Results Summary Table

| # | Claim (short) | Expected | Actual | Confidence | Retrieval | Correct? | Key Finding |
|---|---|---|---|---|---|---|---|
| Q1 | School Term I opens 2 Feb 2026 | `supported` | `outdated` | 1.0  | ✗ | TL-002 superseded TL-001; verdict defensible |
| Q2 | Makerere 76th graduation confirmed | `supported` | `supported` | 1.0  | ✓ | TL-005 duplicate chunks waste top-5 slots |
| Q3 | UCC fraud toll-free reporting | `supported` | `supported` | 1.0 | ✓ | Fastest case (3.28s); verbatim evidence cited |
| Q4 | Uganda banned TikTok 2025 | `refuted` | `unverified` | 1.0 | ✗ | ✗ | **Corpus gap**: TL-022 not in processed/ |
| Q5 | Police issued constable recruitment early | `refuted` | `refuted` | 1.0  | ✓ | UPF denial weighted correctly over TL-035 |
| Q6 | Presidential daughter Facebook loans | `refuted` | `unverified` | 0.0 | X | X | **Corpus gap**: TL-026 not in processed/ |
| Q7 | Ebola outbreak currently active | `outdated` | `outdated` | 1.0 | ✓ | Best result: both TL-027 & TL-029 retrieved |
| Q8 | Police not recruiting constables | `outdated` | `refuted` | 0.9 |  ✗ | TL-035 outweighed TL-034; no date metadata |
| Q9 | Makerere Sem II starts 10 Feb | `supported` | `supported` | 0.95 |  ✓ | TL-030 + TL-005 both retrieved; slowest (74s) |
| Q10 | Schools closed for Ebola | `refuted` | `refuted` | 1.0 | ✓ | TL-033 dominated; cross-domain risk did not occur |
| Q11 | Student loans open 2026/27 | `supported` | `supported` | 1.0 | ✓ | Both TL-003 (Tier 1) + TL-031 (Tier 2) retrieved |
| Q12 | Uganda GDP 7% FY 2026/27 | `unverified` | `unverified` | 1.0 | ✓ | TL-016 retrieved but correctly not over-interpreted |
| Q13 | Makerere VC PhD fellowship Oct 2026 | `unverified` | `unverified` | 0.3 | ✓ | Best-calibrated unverified; nav-bar noise handled well |
| Q14 | Inflation 4.0% Kampala Jan 2026 | `supported` | `supported` | 1.0 |✓ | OCR data survived; exact figure cited |
| Q15 | Compound: TikTok + Ebola + police | `supported` | `supported` | 0.9 |✓ | 2/3 sub-claims verified; TikTok gap flagged honestly |

---

## Notes on Known Pipeline Constraints

**Single-query retrieval:** The `retrieve_evidence` node issues one cosine search
using the raw claim string. Compound claims (Q15) and cross-domain claims (Q10)
are therefore structurally disadvantaged — a multi-proposition query strategy
would be needed to address this.

**No date-awareness in retrieval:** The retriever ranks by semantic similarity
only. For temporal pairs (Q7, Q8, Q9), the model must infer chronology from
document text alone. Retrieval may not surface both the old and new document
in the same top-5 window.

**Document content quality varies:** TL-005, TL-016, TL-019, TL-027, TL-028,
TL-029 are web-scraped files with heavy nav-bar boilerplate. The chunker strips
navigation text, but these documents yield very few substantive chunks. Q2, Q7,
and Q14 are designed to surface whether usable content was extracted.

**Duplicate paths in the index:** TL-005 and TL-006 were indexed twice under
both `education/` and `processed/education/` paths, wasting retrieval slots with
duplicate chunks. The deduplication logic in `IndexCorpusUseCase` should
catch this if both paths resolve to the same file hash, but did not in this run.

**Fact-check documents (TL-022, TL-024, TL-025, TL-026, TL-036) are confirmed
missing from the processed corpus:** These files are registered in
`Corpus_Source_Register.csv` but have **no corresponding file** in
`knowledge/processed/`. This means Q4 (TikTok ban) and Q6 (Facebook loan scam)
will always fall through to UNVERIFIED until those files are added. Q10 (schools
closed for Ebola) is partially covered because TL-033 **is** present. Before
running the full evaluation, consider adding the missing Africa Check files to
close this gap.
