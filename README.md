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

- Python 3.11+
- pip or poetry

### Installation

```bash
# Clone the repository
git clone <repo-url>
cd truthlens

# Create / enter the managed virtual environment (virtualenvwrapper)
mkvirtualenv truthlens   # first time only
workon truthlens

# Install dependencies
pip install -r requirements.txt

# Set up environment variables
cp .env.example .env
# Edit .env with your API keys
```

### Running

```bash
uvicorn src.main:app --reload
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
