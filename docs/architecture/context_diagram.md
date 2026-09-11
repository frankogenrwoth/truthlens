# TruthLens — Context Diagram

**Version:** 1.0
**Date:** September 2026
**Project:** BSE4104 Capstone — AI-Native Claim Verification Agent

---

## 1. System Context Diagram

The context diagram shows TruthLens and its external relationships — the users who interact with it and the external services it depends on.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                                                                             │
│                          EXTERNAL ENTITIES                                  │
│                                                                             │
│    ┌───────────────┐                  ┌───────────────┐                    │
│    │               │                  │               │                    │
│    │     User      │                  │  Foundation   │                    │
│    │               │                  │  Model API    │                    │
│    │  Students,    │                  │  (OpenAI /    │                    │
│    │  Researchers, │                  │  Anthropic)   │                    │
│    │  Journalists, │                  │               │                    │
│    │  General      │                  │               │                    │
│    │  Public       │                  │               │                    │
│    └───────┬───────┘                  └───────┬───────┘                    │
│            │                                  │                            │
│            │  Submits claim                   │  Reasoning,                │
│            │  Receives verdict                │  understanding,            │
│            │                                  │  evidence interpretation   │
│            │                                  │                            │
│            │                                  │                            │
│  ┌─────────┴──────────────────────────────────┴─────────────────┐          │
│  │                                                               │          │
│  │                                                               │          │
│  │                      TRUTHLENS                                │          │
│  │                                                               │          │
│  │              (AI-Native Claim Verification                    │          │
│  │                     System)                                   │          │
│  │                                                               │          │
│  │   Backend API + Agent Orchestrator + Evidence Processor      │          │
│  │   + Verdict Generator + Memory/Trace Store                   │          │
│  │                                                               │          │
│  └─────────┬──────────────────────────────────┬─────────────────┘          │
│            │                                  │                            │
│            │  Retrieves controlled            │  Web search                │
│            │  corpus documents                │  queries + results         │
│            │                                  │                            │
│            │                                  │                            │
│    ┌───────┴───────┐                  ┌───────┴───────┐                    │
│    │               │                  │               │                    │
│    │  Controlled   │                  │   Tavily      │                    │
│    │  Knowledge    │                  │   Web Search  │                    │
│    │  Corpus       │                  │   API         │                    │
│    │               │                  │               │                    │
│    │  (10-50 docs) │                  │               │                    │
│    └───────────────┘                  └───────────────┘                    │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. External Entities Description

### 2.1 User

The primary human actor interacting with TruthLens.

| Property | Detail |
|---|---|
| **Who** | Students, researchers, journalists, general public |
| **Input** | Factual claim text |
| **Output** | Verdict, evidence, source citations, investigation trace |
| **Interaction** | Via web-based user interface |

The user submits a claim and receives the investigation result. The user does not directly interact with the foundation model, tools, or any external API. All interaction is mediated through the backend API.

---

### 2.2 Foundation Model API

An external cloud-hosted large language model service that provides reasoning and language understanding.

| Property | Detail |
|---|---|
| **Provider** | OpenAI or Anthropic (to be selected) |
| **Purpose** | Claim understanding, query generation, evidence interpretation, contradiction detection, verdict reasoning |
| **Access** | API calls from the agent orchestrator |
| **Data flow** | Inbound: queries from orchestrator. Outbound: reasoning results |
| **Controls** | API key in `.env`, rate limiting, token cost monitoring |

The foundation model is treated as an external dependency. TruthLens does not host or train the model. All prompts are versioned and the model's responses are validated before use.

---

### 2.3 Controlled Knowledge Corpus

A curated, internal collection of documents used by the RAG tool.

| Property | Detail |
|---|---|
| **Size** | Approximately 10–50 documents |
| **Source** | Public documents, team-created content, synthetic data |
| **Storage** | Local vector database (ChromaDB or FAISS) |
| **Access** | RAG tool queries only (no direct user access) |
| **Metadata** | Source name, type, publication date, URL, provenance, reliability |

The corpus is assembled during Week 1 and remains under team control. It is not an external service but is shown in the context diagram because it is a distinct data store that the system retrieves from.

---

### 2.4 Tavily Web Search API

An external web search service used to retrieve current information from the internet.

| Property | Detail |
|---|---|
| **Provider** | Tavily |
| **Purpose** | Web search for current evidence related to claims |
| **Access** | API calls from the search tool |
| **Data flow** | Inbound: search queries. Outbound: search results with metadata |
| **Controls** | API key in `.env`, rate limiting, query validation, result filtering |

Search results are treated as evidence or leads, not as automatically authoritative. All queries and results are logged for traceability.

---

## 3. Data Flows

| Flow ID | From | To | Data | Direction |
|---|---|---|---|---|
| F1 | User | TruthLens | Factual claim text | Inbound |
| F2 | TruthLens | User | Verdict, evidence, citations, trace | Outbound |
| F3 | TruthLens | Foundation Model API | Claim analysis and reasoning requests | Outbound |
| F4 | Foundation Model API | TruthLens | Parsed claims, search queries, evidence interpretation, verdict reasoning | Inbound |
| F5 | TruthLens | Controlled Corpus | RAG search queries | Outbound |
| F6 | Controlled Corpus | TruthLens | Relevant document chunks + metadata | Inbound |
| F7 | TruthLens | Tavily API | Web search queries | Outbound |
| F8 | Tavily API | TruthLens | Search results (title, URL, snippet, date) | Inbound |

---

## 4. Trust Boundaries

```
┌──────────────────────────────────────────────────────────────────┐
│                    TRUST BOUNDARY: TruthLens                      │
│                                                                  │
│  Backend API │ Agent Orchestrator │ Evidence Processor            │
│  Verdict Generator │ Memory/Trace Store │ RAG Tool               │
│                                                                  │
│  ┌─────────────────────┐                                         │
│  │  Controlled Corpus  │  (Internal data, team-controlled)      │
│  └─────────────────────┘                                         │
│                                                                  │
└────────────┬──────────────────────────────────┬──────────────────┘
             │                                  │
             │  F3/F4: API calls                │  F7/F8: API calls
             │  (model inference)               │  (web search)
             │                                  │
             ▼                                  ▼
┌────────────────────────┐      ┌────────────────────────────────┐
│  Foundation Model API  │      │       Tavily Web Search API    │
│  (External, untrusted) │      │       (External, untrusted)    │
└────────────────────────┘      └────────────────────────────────┘
```

All external services are treated as untrusted. Data from external sources is validated, logged, and separated from system instructions before being processed by the foundation model.

---

## 5. Summary

TruthLens interacts with four external entities:

1. **User** — submits claims, receives verdicts
2. **Foundation Model API** — provides reasoning and language understanding
3. **Controlled Knowledge Corpus** — provides curated evidence from internal documents
4. **Tavily Web Search API** — provides current web evidence

The system maintains a clear trust boundary between internal components and external services. All external data is treated as untrusted and is validated before use. The user never directly accesses any external service through the system.
