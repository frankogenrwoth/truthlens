# Project Charter: TruthLens

## 1. Business Case & Project Purpose

**Problem:** Users encountering factual claims online lack a structured, evidence-based method to verify them. Manual verification requires searching multiple sources, comparing information, assessing source reliability and collecting citations — a process that is time-consuming and often abandoned after the first search result.

**Purpose:** Build an AI-native claim verification system that conducts bounded, multi-source investigations. TruthLens accepts a factual claim, retrieves evidence from approved sources, compares supporting and contradicting information, and produces an explainable verdict (Supported, Refuted, Mixed, Outdated or Unverified) accompanied by source citations and an inspectable investigation trace. The system does not determine absolute truth — it determines the degree to which a claim is supported by available evidence.

---

## 2. Objectives & Success Criteria

**Core Objective:** Deploy a bounded, multi-step claim verification agent with retrieval-augmented generation, explicit tool integration, persistent memory and observable guardrails within an 8-week perimeter.

**MVP Success Criteria:** A working system demonstrating end-to-end claim submission, multi-source evidence retrieval, evidence comparison, bounded agent workflow, verdict generation with citations, and evaluation across at least 30 controlled scenarios.

---

## 3. Project Scope Boundaries

### In-Scope (MVP)

- **Claim Processing:** Natural-language claim submission and analysis (subject, action, time period, location, factual proposition).
- **Evidence Retrieval:** RAG pipeline over a controlled corpus (10–50 documents) plus web search and social-media retrieval tools.
- **Evidence Comparison:** Source-level supporting/contradicting evidence classification, contradiction detection and source metadata tracking.
- **Bounded Agent:** Goal-directed investigate-plan-act-observe-stop workflow with approved tools, maximum iteration limits and explicit stop conditions.
- **Verdict Generation:** Five-category classification (Supported, Refuted, Mixed, Outdated, Unverified) with confidence indicators and source citations.
- **Investigation Trace:** Human-readable log of agent actions, sources consulted and evidence used per investigation.
- **Persistent Memory:** Storage and retrieval of previous investigation records for continuity and re-evaluation.
- **Evaluation:** 30+ scenario evaluation set covering normal, edge, failure and adversarial cases with observable logs and traces.
- **Guardrails:** Input validation, tool allow-lists, iteration limits, prompt-injection awareness and human-approval controls for high-impact actions.

### Out-of-Scope (Future Work)

- Autonomous internet browsing beyond approved tools.
- Real-time social-media monitoring or automated posting.
- Legal, medical, financial or safety-critical fact determination.
- Training a foundation model from scratch.
- Multi-language claim verification (English only for MVP).
- User accounts, authentication or role-based access beyond the single-user capstone interface.

---

## 4. Delivery Milestones (8-Week Trajectory)

### Week 1 — Problem Framing and AI-Native Requirements

**Focus:** Choose the problem, define users and success criteria, justify AI use, and set agent boundaries.

**Key Activities:**
- Select use case and define the primary end-to-end workflow.
- Write Project Charter (problem, user, pain point, AI value, scope, assumptions, constraints).
- Create 8–12 testable user stories and acceptance criteria.
- Create AI Boundary Matrix (AI responsibilities, deterministic responsibilities, human approval).
- Set up GitHub repository and ClickUp project board.

**Key Deliverables:**
- Project Charter
- User Stories & Acceptance Criteria
- AI Boundary Matrix
- Initial Architecture Diagram
- GitHub + ClickUp Setup

---

### Week 2 — Foundation-Model Engineering and Prompting

**Focus:** Build the smallest useful model-backed capability and establish a tested baseline.

**Key Activities:**
- Select and document foundation model (capability, cost, latency, privacy, access).
- Integrate model into the application.
- Create Prompt Specification v1.0 (role, task, context, constraints, output format, failure behaviour).
- Write 10+ test cases recording expected vs actual behaviour.
- Version at least two meaningful prompt iterations.

**Key Deliverables:**
- Working baseline model interaction
- Model Selection Note
- Prompt Specification + Version History
- 10-Case Prompt Evaluation Table

---

### Week 3 — Context Engineering and RAG

**Focus:** Ground the application in a controlled, traceable knowledge source.

**Key Activities:**
- Assemble controlled corpus (10–50 documents) and record provenance.
- Implement ingestion, chunking, indexing and retrieval.
- Construct model context from retrieved evidence; show sources in responses.
- Write 15+ RAG test questions (answerable, partially answerable, unanswerable).
- Document at least three retrieval/grounding failures and root causes.

**Key Deliverables:**
- Corpus/Source Register
- RAG Architecture Diagram
- Working RAG Pipeline with Source Grounding
- 15-Case RAG Evaluation Results

---

### Week 4 — Tools and Function Calling

**Focus:** Let the model use explicit, safe software capabilities beyond text generation.

**Key Activities:**
- Define at least two tools with purpose, input/output schema, authorization and failure behaviour.
- Implement tool/function calling through the orchestration layer.
- At least one tool performs a simulated side effect (e.g., creating an investigation record).
- Test missing parameters, unauthorized requests, unavailable services and unexpected responses.
- Add human approval before higher-impact actions.

**Key Deliverables:**
- Tool Catalogue and Schemas
- Working Demonstration of Two+ Tools
- Failure/Authorization Test Evidence
- Updated Architecture Diagram

---

### Week 5 — Agent Architecture and Bounded Autonomy

**Focus:** Implement one goal-directed, multi-step workflow with safe stopping.

**Key Activities:**
- Define the multi-step investigation task.
- Design Sense/Context → Plan/Decide → Act/Tool → Observe → Stop/Re-plan loop.
- Set maximum iterations, approved tools, stop conditions and hand-off conditions.
- Implement the agent workflow.
- Capture at least three execution traces including one failure/recovery case.

**Key Deliverables:**
- Agent Architecture Diagram
- Agent Task Contract (goal, tools, state, limits, stop conditions)
- Working Bounded Agent Workflow
- Three Execution Traces

---

### Week 6 — Memory, State and Interoperability

**Focus:** Make workflow state explicit, retain justified memory and connect clear interfaces.

**Key Activities:**
- Model workflow/session state explicitly.
- Implement persistent investigation history (claim, verdict, sources, outcome).
- Document what is stored, why, who can access it, retention and deletion.
- Implement one external integration or document an MCP-style interface.

**Key Deliverables:**
- State Model
- Memory Design and Data Handling Note
- Working Memory/State Demonstration
- Integration or MCP-Style Interface Specification

---

### Week 7 — Evaluation, Observability and Guardrails

**Focus:** Produce evidence that the system is reliable, grounded, inspectable and safe.

**Key Activities:**
- Create 30+ scenario evaluation set (normal, edge, adversarial, tool-failure, unauthorized-action).
- Define measurable criteria (verdict accuracy, groundedness, tool selection, latency, safety).
- Add logs/traces capturing model, prompt, retrieval, tool, latency and outcome evidence.
- Implement input/output validation, tool allow-lists, iteration limits and prompt-injection awareness.
- Build Failure Catalogue with five+ genuine failures and re-test after fixes.

**Key Deliverables:**
- 30+ Scenario Evaluation Dataset and Results
- Observability/Tracing Evidence
- Guardrail Implementation Evidence
- Failure Catalogue with Remediation

---

### Week 8 — Hardening, Final Release and Demonstration

**Focus:** Consolidate into a reproducible release and demonstrate value, evidence and limitations.

**Key Activities:**
- Review requirements, architecture, prompts, RAG, tools, agent limits, memory, tests, security and documentation.
- Fix critical defects; document known limitations.
- Prepare tagged release with README and run instructions.
- Complete 8–12 page final engineering report.
- Prepare 12–15 minute presentation and live demonstration.

**Key Deliverables:**
- Final Tagged Release and README
- Final Engineering Report (8–12 pages)
- Final Evaluation/Evidence Pack
- Presentation Deck and Live Demo
- Completed ClickUp Board and Repository Evidence

---

## 5. Risks & Outstanding Blockers

### Risks

| ID | Risk | Likelihood | Mitigation |
|---|---|---|---|
| R1 | LLM produces fabricated conclusions | High | Require evidence-backed verdicts with source citations; validate before presenting. |
| R2 | External API unavailable | Medium | Mock tools and controlled fallback corpus for offline testing. |
| R3 | Sources contradict each other | High | Explicit contradiction detection; report disagreements transparently. |
| R4 | Agent loops indefinitely | Medium | Maximum iteration limits enforced at orchestration layer. |
| R5 | Prompt injection via retrieved content | Medium | Treat retrieved content as untrusted; apply input validation and sanitization. |
| R6 | High API/model costs | Medium | Cache results, limit queries, use controlled evaluation runs. |
| R7 | Hallucinated citations | High | Validate all cited sources against retrieved documents before presenting. |

### Outstanding Blockers

**Blocker 1 (Model Access):** Specific foundation model selection and API access arrangements are unresolved. Free-tier availability and rate limits may constrain development velocity and evaluation scope.

**Blocker 2 (External Search API):** Tavily or equivalent web search API integration requires account setup and access confirmation. Fallback retrieval strategy needed if access is restricted.

**Blocker 3 (Social Media Integration):** X API access terms and availability for retrieving public posts are undetermined. May need to substitute with mock data or alternative sources.

**Blocker 4 (Corpus Assembly):** The controlled document corpus (10–50 documents) must be sourced, curated and provenance-recorded during Week 1. Delays here cascade into RAG implementation.
