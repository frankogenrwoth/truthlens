# Week 1 Progress Report — TruthLens

**Group:** BSE4104 Capstone — TruthLens
**Week ending:** Thursday 4 September 2026
**Week:** Week 1 — Problem Framing and AI-Native Requirements
**Submitted by:** Dorcus (QA/Security Lead)

---

## 1. Work completed against weekly objectives

| Deliverable | Status | Evidence |
|---|---|---|
| Project Charter | Done | `docs/requirements/project_charter.md` |
| User Stories and Acceptance Criteria | Done | `docs/requirements/TruthLens_User_Stories.docx` — 12 user stories with acceptance criteria |
| AI Boundary Matrix | Done | `docs/requirements/TruthLens_AI_Boundary_Matrix.docx` — 14 tasks classified across AI/deterministic/human-approval |
| Corpus / Source Register | Done | `docs/requirements/TruthLens_Corpus_Source_Register.docx` — 50+ sources across Health, Public Service, Scams/Misinformation |
| Initial Architecture / Context Diagram | Done | `docs/architecture/context_diagram.md` — 4 external entities, 8 data flows, trust boundary map |
| GitHub repository setup | Done | `https://github.com/frankogenrwoth/truthlens` |
| ClickUp project board setup | Done | BSE4104 Capstone — TruthLens workspace |

---

## 2. Key decisions and rationale

**Use case selected: Claim verification for community outreach officers**
TruthLens is designed for Community Outreach / Communications Officers at NGOs and media-literacy organisations in Uganda. The use case was selected because claim verification is a genuine, recurring daily task for this user group, it has clear success criteria (5 verdict categories, source citations, investigation trace), and it maps naturally to a bounded AI agent workflow.

**AI value justification**
Manual claim verification requires a human to search multiple sources, assess credibility, detect contradictions, and synthesise a verdict — a reasoning-heavy task that is time-consuming and error-prone. AI is used for the reasoning, interpretation, ranking, and evidence-synthesis steps. Deterministic software handles all permissions, logging, tool execution, credibility enforcement, and publication controls. No verdict is auto-published — every result requires explicit human approval before reaching the community.

**Five verdict categories**
Supported, Refuted, Mixed, Outdated, Unverified — chosen to reflect the actual range of evidence states a claim can be in. "True/False" was explicitly rejected because it implies absolute certainty; TruthLens determines how well a claim is supported by available evidence, not whether it is objectively true.

**AI Boundary Matrix**
14 workflow tasks were classified. The key principle: AI has latitude over interpretation, planning, ranking, and explanation. Anything touching permissions, limits, logging, credibility enforcement, or publication is fixed and non-negotiable by the model. High-impact actions (publishing to community, adding a source to the trusted corpus, handling legal/medical/financial claims) always route to a human.

**Out-of-scope decisions**
Legal, medical, and financial claims are excluded from verdict generation per the charter. Documents in these domains are retained in the corpus for context but flagged as excluded. This decision avoids professional liability and keeps the system within its competence boundary.

---

## 3. Key deliverable summaries

### Project Charter
Defines the problem (users lack a structured way to verify claims), the purpose (bounded multi-source investigation with explainable verdicts), 8-week milestones, risk register (7 risks including hallucinated citations, prompt injection, agent looping), and 4 outstanding blockers (model access, Tavily API, X API, corpus assembly).

### User Stories (12 stories, US-1 to US-12)
Cover the full end-to-end workflow:
- US-1 to US-6: core claim submission, evidence retrieval, verdict categories, mixed evidence, unverified cases, outdated evidence
- US-7 to US-8: investigation trace visibility, memory of past investigations
- US-9 to US-12: safety and guardrail behaviours — low-credibility source flagging, stop-and-hand-off, high-risk claim refusal, human approval before publishing

Each story has 3-4 testable acceptance criteria grounded in observable system behaviour.

### AI Boundary Matrix
14 tasks mapped across three columns:
- AI may do autonomously: interpret claims, plan investigations, select and rank evidence, produce verdicts, draft community responses
- Deterministic / rule-based: log claims, enforce iteration limits, execute tool calls, check credibility allow-lists, enforce 5-verdict constraint, block high-risk claims, prevent auto-publishing
- Requires human approval: ambiguous risk categories, adding/removing corpus sources, reusing prior verdicts, tool failures, high-risk claim referrals, publishing to community

### Corpus / Source Register
50+ sources identified across 3 domains:
- Health: 17 Ministry of Health documents (excluded from verdict — medical domain per charter)
- Public Service and Government: 20 sources including Constitution of Uganda, Ministry of Public Service documents, UBOS statistics, PesaCheck and Africa Check fact-checks
- Scams, Misinformation and Communications: 7 UCC and PesaCheck sources
- Supplementary: 4 Bank of Uganda documents (excluded — financial domain)

Sources draw from 10 distinct organisations. All sources are publicly accessible without login. Three anchor sources identified: Ministry of Health portal, Parliament/State House, UCC Misinformation FAQs.

### Context Diagram
Shows TruthLens interacting with 4 external entities:
1. User — submits claims, receives verdicts
2. Foundation Model API (Gemini / OpenAI-compatible) — reasoning and language understanding
3. Controlled Knowledge Corpus — curated internal document collection
4. Tavily Web Search API — live web evidence

8 data flows documented. Trust boundary clearly separates internal components from external untrusted services.

---

## 4. Failures / challenges and response

**F1 — Model access blocker**
Specific foundation model selection and API access were unresolved at Week 1. Free-tier availability and rate limits were a concern.
Response: Selected Gemini via OpenAI-compatible endpoint in Week 2 — free tier available, fits the budget.

**F2 — Corpus assembly scope**
Identifying 50+ sources and recording full provenance for each was more time-consuming than expected.
Response: Used a structured CSV register with 12-field provenance metadata and organised sources by topic area. Deprioritised medical and financial sources (retained for context, excluded from verdict generation).

**F3 — X API access undetermined**
X (Twitter) API access for social media retrieval was flagged as a blocker in the charter.
Response: Tavily web search was adopted as the primary live-search tool. X integration was deferred to future work.

---

## 5. Evidence links

**GitHub:** `https://github.com/frankogenrwoth/truthlens`

**Key files:**
- `docs/requirements/project_charter.md`
- `docs/requirements/TruthLens_AI_Boundary_Matrix.docx`
- `docs/requirements/TruthLens_User_Stories.docx`
- `docs/requirements/TruthLens_Corpus_Source_Register.docx`
- `docs/architecture/context_diagram.md`

**ClickUp:** BSE4104 Capstone — TruthLens, Week 1 folder

---

## 6. Individual contribution summary

| Member | Task owned | Evidence |
|---|---|---|
| **Frank** (Project/Requirements Lead) | Project Charter, AI Boundary Matrix, initial architecture design, GitHub setup | `docs/requirements/project_charter.md`, `docs/architecture/` |
| **Saul** (Application/Integration Lead) | Context diagram, ClickUp board setup, GitHub repository structure | `docs/architecture/context_diagram.md` |
| **Dorcus** (QA/Security Lead) | User Stories and Acceptance Criteria, Corpus/Source Register, Week 1 report | `docs/requirements/TruthLens_User_Stories.docx`, `docs/requirements/TruthLens_Corpus_Source_Register.docx` |

---

## 7. Plan for Week 2 (Foundation-Model Engineering and Prompting)

- **Frank:** Select and document foundation model; integrate model into application; write Prompt Specification v1.0
- **Saul:** Set up API access; wire model into the backend; test basic model interaction
- **Dorcus:** Design 10+ prompt test cases; run evaluation against Prompt v1.0; document failures and adjustments
