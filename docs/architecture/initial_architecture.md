# TruthLens — Initial System Architecture

**Version:** 1.0
**Date:** September 2026
**Project:** BSE4104 Capstone — AI-Native Claim Verification Agent

---

## 1. Architecture Overview

TruthLens is an AI-native, agent-based system that conducts bounded investigations of factual claims. The architecture follows a layered design with clear separation between the user interface, application logic, AI orchestration, evidence retrieval, and result generation.

The system is built around a **single bounded agent workflow** that receives a claim, plans an investigation, retrieves evidence from approved sources, compares the evidence, and produces an explainable verdict. The foundation model is used for reasoning and language understanding, while deterministic software controls tool access, validation, workflow limits, and data storage.

---

## 2. System Components

### 2.1 User Interface

The user interface is the entry point for all user interaction. It provides:

- A claim submission form where the user enters a factual claim
- A results view displaying the verdict, confidence level, supporting evidence, source citations, and investigation trace
- Loading indicators during the investigation process

The UI communicates with the backend via a REST API. It does not directly access the foundation model, tools, or any external service.

**Technologies:** HTML/CSS/JavaScript (or React), served by the backend

---

### 2.2 Backend API

The backend API is a FastAPI application that serves as the central coordination layer. It is responsible for:

- Receiving claim submissions from the UI
- Validating input parameters
- Initiating the agent investigation workflow
- Returning the completed verdict and investigation trace to the UI
- Managing session state and investigation history

The backend does not perform any AI reasoning. It delegates all model-dependent decisions to the agent orchestrator and foundation model.

**Technologies:** Python, FastAPI, Uvicorn

---

### 2.3 Agent Orchestrator

The agent orchestrator is the central decision-making component of TruthLens. It implements a bounded, goal-directed workflow using the following cycle:

```
Sense → Plan → Act → Observe → Stop / Re-plan
```

The orchestrator is responsible for:

- **Sense:** Receiving the user claim and current investigation state
- **Plan:** Determining what investigation steps are needed (e.g., search for evidence, check for contradictions)
- **Act:** Selecting and invoking approved tools (RAG tool or search tool)
- **Observe:** Processing tool results and updating investigation state
- **Stop / Re-plan:** Deciding whether sufficient evidence has been gathered to produce a verdict, or whether further investigation is required

**Bounded autonomy controls:**

| Control | Value |
|---|---|
| Maximum investigation iterations | Configurable (default: 5) |
| Approved tools | RAG tool, Search tool |
| Stop condition | Sufficient evidence gathered OR max iterations reached |
| Human hand-off | User can cancel at any time |

The orchestrator does not have access to arbitrary code execution, external system modification, or any tools beyond the approved list. All tool invocations are validated and logged.

---

### 2.4 Foundation Model

The foundation model provides the language understanding and reasoning capabilities for the system. It is accessed by the agent orchestrator for:

- Understanding and parsing the user's claim
- Identifying key entities, dates, and factual propositions
- Generating appropriate search queries for the search tool
- Interpreting and evaluating retrieved evidence
- Comparing evidence from multiple sources
- Detecting contradictions or inconsistencies
- Producing the final verdict and reasoning explanation

The model does not directly access the internet, databases, or any external service. All information reaching the model passes through the orchestrator and is grounded in tool-retrieved evidence.

**Selection criteria:** Accessibility, cost, latency, context window size, and instruction-following ability.

---

### 2.5 RAG Tool

The RAG (Retrieval-Augmented Generation) tool provides access to TruthLens's controlled knowledge corpus. It is responsible for:

- Accepting a query from the agent orchestrator
- Searching the indexed corpus for relevant documents
- Returning retrieved document chunks with metadata (source name, date, URL, provenance)

**Corpus:** A curated set of approximately 10–50 publicly available or team-created documents. Each document includes provenance metadata.

**Technologies:** ChromaDB or FAISS for vector storage, Google Gemini Embedding 2 (`gemini-embedding-2`) embeddings

The RAG tool is an internal tool with no external network access. It operates entirely on the pre-ingested controlled corpus.

---

### 2.6 Search Tool

The search tool provides access to current external information through the Tavily web search API. It is responsible for:

- Accepting a search query from the agent orchestrator
- Querying the Tavily API for relevant web results
- Returning search results with metadata (title, URL, snippet, publication date)

The search tool is an external tool and is subject to the following controls:

| Control | Description |
|---|---|
| Tool allow-list | Only Tavily is permitted |
| Query validation | Queries are validated before execution |
| Result filtering | Results are filtered for relevance and basic quality |
| Rate limiting | API call limits are enforced |
| Logging | All queries and results are recorded |

Results from the search tool are treated as evidence or leads, not as automatically authoritative sources.

**Technologies:** Tavily API

---

### 2.7 Evidence Processor

The evidence processor receives raw evidence from both the RAG tool and the search tool and performs structured analysis. It is responsible for:

- **Source comparison:** Identifying similarities and differences across retrieved sources
- **Evidence classification:** Categorizing each piece of evidence as supporting, contradicting, or unrelated to the claim
- **Contradiction detection:** Identifying cases where sources disagree on factual points
- **Relevance scoring:** Assessing how closely each piece of evidence relates to the claim
- **Source quality assessment:** Recording source metadata and reliability indicators

The evidence processor uses deterministic logic for metadata handling and may use the foundation model for semantic comparison and contradiction interpretation.

---

### 2.8 Verdict Generator

The verdict generator produces the final assessment of the claim based on the processed evidence. It is responsible for:

- Selecting the appropriate verdict category:

| Verdict | Meaning |
|---|---|
| **Supported** | Evidence from credible sources strongly supports the claim |
| **Refuted** | Evidence from credible sources contradicts the claim |
| **Mixed** | Some evidence supports, some contradicts |
| **Outdated** | The claim was previously supported but evidence is no longer current |
| **Unverified** | Insufficient evidence to reach a conclusion |

- Calculating a confidence level based on evidence quantity, source quality, and consistency
- Compiling the list of sources and citations used in the assessment
- Generating a human-readable explanation of the reasoning behind the verdict

The verdict is bounded: the system does not claim to establish absolute truth, only to report what the available evidence indicates.

---

### 2.9 Memory and Trace Store

The memory and trace store maintains a record of all investigations. It is responsible for:

- **Investigation history:** Storing completed investigation records (claim, verdict, confidence, sources, evidence, timestamp)
- **Session state:** Maintaining the state of active investigations (current iteration, evidence collected, search history)
- **Trace logging:** Recording each action taken by the agent orchestrator, including tool invocations, results, and decisions

Each investigation record contains:

```text
Investigation ID
Claim text
Timestamp
Verdict
Confidence
Sources consulted (with metadata)
Evidence collected
Investigation actions/trace
Outcome status
```

Memory is used for historical lookup and continuity, not for silently influencing future verdicts. Previous investigations can be inspected and re-evaluated.

**Technologies:** SQLite or JSON-based storage

---

## 3. Component Interaction Diagram

The following diagram shows how the components interact during a typical claim verification workflow:

```
┌──────────────────────────────────────────────────────────────────────┐
│                         User Interface                               │
│                    (Claim Submission + Results)                       │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
                                │  Submit claim / Receive verdict
                                ↓
┌──────────────────────────────────────────────────────────────────────┐
│                           Backend API                                │
│                    (FastAPI — Routing, Validation)                   │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
                                │  Initiate investigation
                                ↓
┌──────────────────────────────────────────────────────────────────────┐
│                       Agent Orchestrator                              │
│                                                                      │
│    ┌─────────────────────────────────────────────────────────┐       │
│    │            Bounded Investigation Loop                    │       │
│    │                                                         │       │
│    │    Sense → Plan → Act → Observe → Stop / Re-plan       │       │
│    │                                                         │       │
│    │    Max iterations: 5                                    │       │
│    │    Approved tools: RAG Tool, Search Tool                │       │
│    └─────────────────────────────────────────────────────────┘       │
│                                │                                     │
│            ┌───────────────────┼───────────────────┐                 │
│            │                   │                   │                 │
│            │   Query/Act       │   Query/Act       │                 │
│            ↓                   ↓                   ↓                 │
│    ┌──────────────┐   ┌──────────────┐   ┌──────────────────┐      │
│    │      RAG     │   │   Search     │   │  Foundation      │      │
│    │      Tool    │   │   Tool       │   │  Model           │      │
│    └──────┬───────┘   └──────┬───────┘   │  (LLM Reasoning) │      │
│           │                  │           └──────────────────┘      │
│           ↓                  ↓                                      │
│    ┌──────────────┐   ┌──────────────┐                              │
│    │  Controlled  │   │   Tavily     │                              │
│    │  Corpus      │   │   Web API    │                              │
│    └──────────────┘   └──────────────┘                              │
│            │                   │                                     │
│            │    Evidence       │    Evidence                         │
│            └─────────┬─────────┘                                    │
│                      ↓                                              │
│            ┌───────────────────┐                                    │
│            │  Evidence         │                                    │
│            │  Processor        │                                    │
│            │                   │                                    │
│            │  Source compare   │                                    │
│            │  Classification   │                                    │
│            │  Contradiction    │                                    │
│            └────────┬──────────┘                                    │
│                     ↓                                               │
│            ┌───────────────────┐                                    │
│            │  Verdict          │                                    │
│            │  Generator        │                                    │
│            │                   │                                    │
│            │  Verdict + Cites  │                                    │
│            └────────┬──────────┘                                    │
│                     │                                               │
│                     ↓                                               │
│            ┌───────────────────┐                                    │
│            │  Memory / Trace   │                                    │
│            │  Store            │                                    │
│            └───────────────────┘                                    │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
                                │  Verdict + Evidence + Trace
                                ↓
┌──────────────────────────────────────────────────────────────────────┐
│                         User Interface                               │
│              (Verdict, Evidence, Citations, Trace)                   │
└──────────────────────────────────────────────────────────────────────┘
```

---

## 4. Data Flow Summary

The data flows through the system in the following sequence:

| Step | From | To | Data |
|---|---|---|---|
| 1 | User | UI | Factual claim text |
| 2 | UI | Backend API | Claim submission request |
| 3 | Backend API | Agent Orchestrator | Investigation request |
| 4 | Agent Orchestrator | Foundation Model | Claim analysis request |
| 5 | Foundation Model | Agent Orchestrator | Parsed claim, entities, search queries |
| 6 | Agent Orchestrator | RAG Tool | Corpus search query |
| 7 | RAG Tool | Controlled Corpus | Vector similarity search |
| 8 | Controlled Corpus | RAG Tool | Relevant document chunks |
| 9 | RAG Tool | Agent Orchestrator | Retrieved evidence + metadata |
| 10 | Agent Orchestrator | Search Tool | Web search query |
| 11 | Search Tool | Tavily API | Search request |
| 12 | Tavily API | Search Tool | Web search results |
| 13 | Search Tool | Agent Orchestrator | Retrieved evidence + metadata |
| 14 | Agent Orchestrator | Evidence Processor | All retrieved evidence |
| 15 | Evidence Processor | Agent Orchestrator | Classified/compared evidence |
| 16 | Agent Orchestrator | Verdict Generator | Processed evidence + claim |
| 17 | Verdict Generator | Memory Store | Investigation record |
| 18 | Verdict Generator | Agent Orchestrator | Verdict + confidence + citations |
| 19 | Agent Orchestrator | Backend API | Complete investigation result |
| 20 | Backend API | UI | Verdict, evidence, sources, trace |
| 21 | UI | User | Rendered results |

---

## 5. AI Boundary Matrix

| Responsibility | AI (Model) | Deterministic Software | Human |
|---|:---:|:---:|:---:|
| Understand claim | ✓ | | |
| Identify entities and dates | ✓ | | |
| Generate search queries | ✓ | | |
| Validate tool parameters | | ✓ | |
| Enforce source allow-list | | ✓ | |
| Retrieve corpus documents | | ✓ | |
| Execute web search | | ✓ | |
| Enforce iteration limit | | ✓ | |
| Compare evidence | ✓ | | |
| Detect contradictions | ✓ | | |
| Assess source relevance | ✓ | | |
| Determine investigation continuation | ✓ | | |
| Produce verdict | ✓ | | |
| Generate explanation | ✓ | | |
| Store investigation history | | ✓ | |
| Log agent actions | | ✓ | |
| Validate input/output | | ✓ | |
| Review final verdict | | | ✓ |

---

## 6. Technology Stack

| Component | Technology |
|---|---|
| Backend API | Python, FastAPI, Uvicorn |
| Foundation Model | OpenAI or Anthropic (to be selected) |
| Vector Store | ChromaDB or FAISS |
| Embeddings | Gemini Embedding 2 (`gemini-embedding-2`) |
| Web Search | Tavily API |
| Memory Storage | SQLite or JSON |
| Frontend | HTML/CSS/JavaScript (or React) |
| Version Control | Git + GitHub |
| Task Management | ClickUp |

---

## 7. Security and Guardrails

| Control | Implementation |
|---|---|
| Tool allow-list | Only RAG tool and Search tool are accessible to the agent |
| Input validation | All user inputs are validated at the backend API layer |
| Query validation | Search queries are validated before execution |
| Iteration limit | Maximum investigation iterations enforced by orchestrator |
| Result logging | All tool calls, results, and decisions are logged |
| Retrieved content treatment | All retrieved content is treated as untrusted data |
| No autonomous actions | System does not post, publish, modify external systems, or contact users |
| API key management | Secrets stored in `.env`, never committed to repository |
| Prompt injection awareness | Retrieved content is separated from system instructions |

---

## 8. Constraints and Assumptions

### Constraints

- 8-week development period
- Limited API usage budget
- Model latency and token costs
- Controlled corpus of ~10–50 documents
- External API availability and rate limits
- No access to confidential or proprietary datasets

### Assumptions

- Foundation model APIs will remain accessible during development
- Tavily API will provide sufficient access for testing
- Public and team-created data will suffice for the controlled corpus
- Users will treat verdicts as evidence assessments, not absolute truth

---

## 9. Future Refinements

This initial architecture will be refined during Weeks 2–6 as components are implemented:

- **Week 2:** Foundation model selection and prompt engineering
- **Week 3:** RAG pipeline implementation and corpus assembly
- **Week 4:** Tool integration and function calling
- **Week 5:** Agent workflow implementation and bounded autonomy
- **Week 6:** Memory, state, and external integration refinements

---

## 10. References

1. Osmani, A. (2025). *Beyond Vibe Coding: From Coder to AI-Era Developer*. O'Reilly Media.
2. Huyen, C. (2025). *AI Engineering: Building Applications with Foundation Models*. O'Reilly Media.
3. Lanham, M. (2025). *AI Agents in Action*. Manning Publications.
