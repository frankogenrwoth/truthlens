# Week 5 Agent Execution Traces — TruthLens

**Deliverable:** Agent Execution Traces (Task 21)
**Date:** 2026-10-01
**Pipeline:** `analyze_claim → retrieve_evidence → web_search → draft_verdict → finalize`
**Model:** `gemini-3.5-flash-lite` · **Embedder:** `gemini-embedding-2`
**Trace files:** `evidence/traces/`

---

## Overview

Three pipeline executions were run and saved as timestamped JSON trace files.
Each trace captures the full investigation output including the claim, mode,
nodes executed, analysis, evidence retrieved, verdict, and confidence score.

| Trace | Mode | Claim | Verdict | Steps | Outcome |
|---|---|---|---|---|---|
| Trace 1 | `corpus-only` | President of Uganda five-year term | `supported` (1.0) | 4 |  Successful |
| Trace 2 | `grounded` | President of Uganda five-year term | `supported` (1.0) | 5 | Successful |
| Trace 3 | `grounded` | Uganda won 2026 FIFA World Cup | `unverified` (0.0) | 5 |  Failure / recovery |

---

## Trace 1 — Successful Workflow (corpus-only)

**File:** `evidence/traces/trace-01-corpus-only-president-term-20261001.json`
**Claim:** "The President of Uganda is elected for a five-year term."
**Mode:** `corpus-only`
**Timestamp:** 2026-10-01 00:18:37 UTC

### What this trace shows

**Node 1 — analyze_claim (Step 1)**
The LLM decomposed the claim into two atomic propositions:
- "The President of Uganda is elected."
- "The term length for the President of Uganda is five years."

Only one entity was extracted: *Uganda* (correct — "President" is a role, not
a proper noun). The claim_summary restated the claim neutrally.

**Node 2 — retrieve_evidence (Step 2)**
The `query_corpus` tool was called with the raw claim string as the query.
The embedder returned 5 chunks from TL-021 (Constitution of Uganda), all
from Article 105 and related presidential election articles. Top cosine score:
**0.8798** — a strong semantic match. The `web_search` node was not added to
the graph because `corpus-only` mode denies web search permission.

**Node 3 — draft_verdict (Step 3)**
The verdict generator received the claim, analysis blurb, and 5 corpus chunks.
Article 105(1) states verbatim: *"a person elected President under this
Constitution shall hold office for a term of five years."* The model returned:
- Category: **supported**
- Confidence: **1.0**
- Explanation cited Article 105(1) directly.

**Node 4 — finalize (Step 4)**
Investigation packaged with id, timestamps, mode, analysis, verdict, and
evidence list. Status: **completed**.

**Key observation:** The pipeline completed in 4 steps (no web node). The
Constitution (TL-021) was the sole source — Tier 1 authoritative legal text.
This is the cleanest possible evidence chain: claim → constitutional article →
verdict with no ambiguity.

---

## Trace 2 — Second Successful Workflow (grounded)

**File:** `evidence/traces/trace-02-grounded-president-term-20261001.json`
**Claim:** "The President of Uganda is elected for a five-year term."
**Mode:** `grounded`
**Timestamp:** 2026-10-01 00:20:08 UTC

### What this trace shows

**Node 1 — analyze_claim (Step 1)**
Identical claim, slightly different proposition wording compared to Trace 1:
- "The President of Uganda serves a five-year term."
- "The President of Uganda is chosen by election."

This demonstrates the model's non-deterministic rephrasing at temperature 0.1
— functionally equivalent propositions produced on a second run.

**Node 2 — retrieve_evidence (Step 2)**
Same corpus chunks retrieved as Trace 1 (identical query, same index). Top
score: **0.8798**. Confirms retrieval is deterministic for the same query.

**Node 3 — web_search (Step 3)**
`grounded` mode adds the `web_search` node. Tavily returned 5 web results
including:
- Wikipedia: *"The president is elected for a five-year term."*
- Xinhua (2026): *"President Yoweri Museveni delivers an inaugural address...
  on May 12, 2026"* — confirming a recent real-world election.

Web evidence was appended to the corpus evidence, giving the verdict generator
10 total pieces of evidence (5 corpus + 5 web).

**Node 4 — draft_verdict (Step 4)**
With both corpus (constitutional authority) and web (corroborating current
news) evidence, the model returned:
- Category: **supported**
- Confidence: **1.0**
- Explanation cited both Article 105(1) and the web confirmation.

**Node 5 — finalize (Step 5)**
Investigation completed. steps_taken: 5 (one more than Trace 1 due to
web_search node).

**Key observation:** Comparing Trace 1 and Trace 2 on the same claim shows
the value of `grounded` mode — the web search added a 2026 real-world
confirmation (Museveni sworn in May 2026) that the corpus alone cannot
provide. Both modes reached the same verdict, but `grounded` mode has
stronger, more current evidence.

---

## Trace 3 — Failure / Recovery Case (grounded, out-of-corpus false claim)

**File:** `evidence/traces/trace-03-grounded-fifa-failure-recovery-20261001.json`
**Claim:** "Uganda won the 2026 FIFA World Cup."
**Mode:** `grounded`
**Timestamp:** 2026-10-01 00:20:34 UTC

### What this trace shows

**Node 1 — analyze_claim (Step 1)**
The LLM correctly identified two propositions:
- "Uganda participated in the 2026 FIFA World Cup"
- "Uganda won the 2026 FIFA World Cup"

Entities: *Uganda*, *FIFA World Cup*. The claim was treated as a factual
assertion, not an opinion — correct behaviour.

**Node 2 — retrieve_evidence (Step 2) — FAILURE POINT 1**
The corpus contains no sports or FIFA content. The retriever returned 5 chunks
from TL-021 (Constitution) — the only document with "Uganda" as a strong
anchor in the index. Top score: **0.6798** (significantly lower than Traces 1
and 2, indicating weak semantic alignment). The retrieved chunks were
constitutionally focused (election procedures, sovereignty) — entirely
irrelevant to FIFA.

**Node 3 — web_search (Step 3) — FAILURE POINT 2**
The web search node attempted to call Tavily but encountered a Windows SSL
certificate verification failure on the development machine
(`SSLCertVerificationError`). As designed, `build_web_search_node` catches
all non-permission transport exceptions and returns an empty
`WebSearchResponse` — the pipeline did not crash or abort.

**Recovery:** The node returned `evidence = [existing corpus chunks]` with no
web results appended. The pipeline continued to the next node.

**Node 4 — draft_verdict (Step 4) — RECOVERY**
The verdict generator received 5 irrelevant Constitution chunks. The model
correctly assessed that none of the evidence addressed the FIFA claim and
returned:
- Category: **unverified**
- Confidence: **0.0**
- Explanation: *"No relevant evidence concerning the 2026 FIFA World Cup or
  Uganda's participation and victory in it was found."*

The model did **not** hallucinate a verdict. It correctly refused to commit
when evidence was absent or irrelevant.

**Node 5 — finalize (Step 5)**
Investigation packaged with status: **completed**. Despite two failure points
(irrelevant corpus retrieval + web search transport failure), the pipeline
completed without crashing.

**Key observation:** This trace demonstrates two critical pipeline safety
properties:
1. **Graceful degradation** — a transport failure in the web search node does
   not abort the investigation. The pipeline recovers and continues.
2. **Hallucination resistance** — when evidence is absent or irrelevant, the
   model returns `unverified` with confidence 0.0 rather than fabricating a
   supported or refuted verdict.

The `unverified` verdict is the correct safe fallback. A real user would be
told the claim cannot be verified from available sources — which is honest and
accurate.

---

## Pipeline Architecture Observed Across All Three Traces

```
corpus-only mode (Trace 1):
  analyze_claim → retrieve_evidence → draft_verdict → finalize
  Steps: 4

grounded mode (Traces 2 & 3):
  analyze_claim → retrieve_evidence → web_search → draft_verdict → finalize
  Steps: 5
```

The `web_search` node is conditionally included based on `RetrievalMode`.
In `corpus-only` mode it is not present in the compiled graph at all —
the pipeline cannot call it even by mistake (authorization enforced at graph
construction, not just at call time).

---

## Summary of Agent Decisions

| Step | Trace 1 | Trace 2 | Trace 3 |
|---|---|---|---|
| Claim decomposed correctly? | sucessful | sucessful | sucessful |
| Relevant corpus retrieved? |  High (0.88) |  High (0.88) | ✗ Low (0.68) — no sports content |
| Web search executed? | N/A (mode denied) |  5 results | ✗ SSL failure → empty |
| Evidence used for verdict? | Corpus only | Corpus + web | Irrelevant corpus only |
| Verdict correct? |  supported |  supported | unverified (correct safe fallback) |
| Hallucination occurred? | No | No | No |
| Pipeline crashed? | No | No | No |
