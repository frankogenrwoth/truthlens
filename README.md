# TruthLens

**An Explainable Multi-Source Agent for Claim Verification**

BSE4104 — Emerging Trends in Software Engineering
Makerere University | College of Computing and Information Sciences | Department of Networks

---

## Overview

TruthLens is an AI-native claim verification system that helps users assess the credibility of factual claims by gathering and comparing evidence from multiple approved information sources.

Rather than presenting claims as simply "true" or "false," TruthLens classifies claims as **Supported, Refuted, Mixed, Outdated, or Unverified** — providing evidence and sources so users can independently inspect the basis of each result.

## Key Features

- **Claim Analysis** — Identifies key entities, dates, and factual propositions
- **Multi-Source Retrieval** — Searches approved sources via RAG and external APIs
- **Evidence Comparison** — Detects supporting, contradicting, and unrelated information
- **Bounded Agent Workflow** — Multi-step investigation with approved tools and stop conditions
- **Explainable Verdicts** — Evidence-backed assessments with source citations
- **Investigation Memory** — Tracks previous investigations for continuity

## Tech Stack

- **Backend:** Python, FastAPI
- **AI/ML:** Google Gemini (via OpenAI-compatible API), RAG pipeline
- **Embeddings:** Gemini Embedding 2 (`gemini-embedding-2`)
- **Vector Store:** ChromaDB / FAISS (TBD)
- **External APIs:** Tavily (web search), X API (social media)
- **Task Management:** ClickUp
- **Version Control:** Git + GitHub

## Project Structure

```
truthlens/
├── README.md
├── .env.example
├── docs/
│   ├── requirements/        # User stories, acceptance criteria, project charter
│   ├── architecture/        # System design, diagrams, decisions
│   ├── weekly-reports/      # Weekly progress reports
│   └── evaluation/          # Evaluation datasets, results, analysis
├── prompts/                 # Versioned prompt specifications
├── knowledge/               # Corpus metadata and provenance (no restricted data)
├── src/                     # Application source code
├── tests/                   # Unit, integration, and evaluation tests
└── evidence/
    ├── traces/              # Agent execution traces
    ├── screenshots/         # UI and demo screenshots
    └── demo/                # Demo materials
```

## Getting Started

### Prerequisites

- Python 3.11+ (developed on 3.14)
- A Gemini API key (optional — everything also runs offline with mock LLM + embeddings)

### Setup

```bash
# 1. Create the virtual environment and install dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Configure environment (add your GEMINI_API_KEY if you have one)
cp .env.example .env
```

No API key? No problem — TruthLens automatically falls back to offline **mock** LLM + embedding clients, so the full flow runs locally.

### Index the corpus

The workflow retrieves evidence from a pre-computed vector store (`embeddings.db`), so index the knowledge base first:

```bash
python scripts/index_corpus.py            # live Gemini embeddings
python scripts/index_corpus.py --mock     # offline, deterministic
python scripts/index_corpus.py --force    # rebuild every embedding (after key/embedding-model changes)
```

Sources optionally carry a `[{metadata ... }]` header (title, org, URL, tier, ...). It's stripped before indexing and stored with the embeddings so results trace back to their source — the indexer prompts for any missing required keys. See `knowledge/corpus/README.md`.

### Run

```bash
# Verify a claim from the CLI
python -m src "Uganda is one of the largest coffee producers in Africa"

# Start the HTTP API — interactive docs at http://localhost:8000/docs
python -m src --serve --reload
```

## Team

| Role | Member |
|---|---|
| Project/Requirements Lead | TBD |
| Application/Integration Lead | TBD |
| AI Engineering Lead | TBD |
| Quality/Security Lead | TBD |
| DevOps/Documentation Lead | TBD |

## Academic Integrity

This project uses AI tools as part of the BSE4104 curriculum. All AI-assisted work is reviewed, tested, and explained by team members. See the AI Engineering Log in `docs/` for declarations.

## License

Academic project — not for production use.
