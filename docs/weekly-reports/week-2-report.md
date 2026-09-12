# Week 2 Progress Report — TruthLens

**Group:** BSE4104 Capstone — TruthLens
**Week ending:** Friday 11 September 2026
**Week:** Week 2 — Foundation-Model Engineering and Prompting
**Submitted by:** Frank (Project/Requirements Lead) / Group leader

---

## 1. Work completed against weekly objectives

| Deliverable | Status | Where |
|---|---|---|
| 1. Working baseline model interaction | **Done** | Gemini 3.5 Flash Lite integrated and callable via CLI and HTTP API; verified end-to-end |
| 2. Model Selection Note ≤1 page | **Done** | `docs/requirements/model_selection_note.md` |
| 3. Prompt Specification v1.0 + version history | **Done** | `prompts/claim-analyzer-v1.0.md`, `prompts/prompts.yml` (registry `VERSION: 1.0`) |
| 4. 10-case prompt evaluation table | **Done** | `docs/evaluation/week2-prompt-evaluation.md` + raw evidence |
| 5. Week 2 progress report (this document) | In progress | `docs/weekly-reports/week-2-report.md` |

**Baseline working interaction:** a claim is submitted, the `claim_analyzer` prompt runs it through `gemini-3.5-flash-lite` (OpenAI-compatible endpoint), and structured JSON (`claim_summary`, `entities`, `propositions`) is returned. The app uses clean-architecture layering (`src/domain`, `application`, `infrastructure`, `adapters`) wired by `dependency_injector`, with an offline mock client as the no-key fallback.

## 2. Key engineering decisions and rationale

- **Model — Gemini 3.5 Flash Lite:** strong price-performance with reasoning and structured-output support; free-tier (~1k req/day) fits the capstone budget. Accessed via Google's OpenAI-compatible endpoint so the existing `openai`/`langchain-openai` stack is reused and the provider stays swappable. Full trade-offs (capability, cost, latency, privacy, access) are in the Model Selection Note.
- **Prompt schema locked to the domain contract:** the `claim_analyzer` JSON keys map directly to `ClaimAnalysisModel`, so the prompt's output format is contract-bound and evaluation is controlled.
- **v1.0 improved over the initial draft:** adds explicit context, constraints (atomic propositions, proper-noun entities with dates moved out of `entities`), an output example, and defined failure behaviour (opinions/questions, empty input).
- **Team decision (brief 9.6):** keep v1.0 as the stable Week-2 baseline; evaluation failures are documented as v2-change candidates rather than applied mid-week.

## 3. Failures / challenges and response

- **F1 — Opinion treated as a claim (c04):** "Uganda has the best food in East Africa" produced a fabricated proposition. Root cause: the non-claim rule is conditional and opinions slip past. Response: recorded as v2 candidate (explicit `is_claimable` refusal key).
- **F2 — Empty-input sentinel mismatch (c09):** the model described the system prompt instead of returning `UNREADABLE_INPUT`. Response: recommended moving empty-input rejection to deterministic validation before the model call (v2 candidate).
- **Model-name inconsistency:** the selection note named `gemini-2.5-flash` while `config.py`/`.env` used `gemini-3.5-flash-lite`. Response: aligned all references to the actually-running model and re-verified the loader.
- **Eval result:** 9/11 cases pass (82%), with 11/11 structured JSON calls succeeding against the live model — no transport/tooling failures.

## 4. Evidence links

**GitHub (https://github.com/frankogenrwoth/truthlens):**
- `3228367` feat: wire baseline Gemini model interaction end-to-end — https://github.com/frankogenrwoth/truthlens/commit/3228367
- `7ce985d` feat: add versioned YAML prompt registry with PromptLoader — https://github.com/frankogenrwoth/truthlens/commit/7ce985d
- `fc2bc8e` docs: Week 2 model selection note; GeminiLLMClient rename — https://github.com/frankogenrwoth/truthlens/commit/fc2bc8e
- `253e2b2` feat: Gemini-backed LLM client via OpenAI-compatible interface — https://github.com/frankogenrwoth/truthlens/commit/253e2b2
- `c648b3f` feat: FastAPI HTTP entry point with dependency_injector container — https://github.com/frankogenrwoth/truthlens/commit/c648b3f

**Prompt/eval artefacts:** `prompts/claim-analyzer-v1.0.md`, `prompts/prompts.yml`, `docs/evaluation/week2-prompt-evaluation.md`, `evidence/evaluation/claim-analyzer-v1.0-20260912-090904.json`.

**ClickUp (workspace: BSE4104 Capstone - TruthLens):**
- Workspace/board — https://app.clickup.com/1200440000000617
- Week 2 folder "*Week 2 – Foundation-Model Engineering and Prompting*": tasks *Model Selection & Integration*, *Prompt Engineering*, *Prompt Evaluation*, *Week 2 Progress Report* — all with owners, priorities and due dates (7–11 Sep 2026), statuses tracked to Done/In Progress, and linked to the artefacts above.

## 5. Individual contribution summary

| Member | Task owned (Week 2) | Evidence |
|---|---|---|
| **Frank** (Project/Requirements + AI Engineering Lead) | Model research; Model Selection Note; model parameters; Prompt Spec v1.0 + registry + version history; design rationale; progress report draft | Git commits `fc2bc8e`, `7ce985d`, `3228367`; `docs/requirements/model_selection_note.md`, `prompts/claim-analyzer-v1.0.md`, `prompts/prompts.yml` |
| **Saul** (Application/Integration + QA/Security Lead) | Model integration; basic interaction tests; 10-case prompt evaluation (design, live run, table, failure analysis) | `src/` integration (commit `3228367`, `253e2b2`); `docs/evaluation/week2-prompt-evaluation.md`, `evidence/evaluation/claim-analyzer-v1.0-20260912-090904.json` |
| **Dorcus** (DevOps/Documentation Lead) | API access/env setup; rate-limit config documented; ClickUp board/task setup; evidence-link collection | `.env.example`, `src/config.py`; ClickUp workspace https://app.clickup.com/1200440000000617; evidence/ folder |

## 6. Plan for Week 3 (Context Engineering & RAG)

- **Corpus assembly (Saul):** source 10–50 public/team-authored documents, record provenance in a Source Register (`knowledge/`).
- **RAG pipeline (Frank):** chunking/embedding/indexing/retrieval; decision on embedding model documented.
- **RAG evaluation (Saul):** 15 questions (5 answerable / 5 partial / 5 unanswerable) with pass/fail table and 3+ retrieval failure analyses.
- **Prompt v2 iteration (Frank):** apply F1/F2 v2 candidates from the Week-2 evaluation during RAG integration.
- **Blockers to resolve:** Tavily/API access confirmation (blocker W2), corpus readiness for Week 3 start.