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

Investigation retention is 90 days from the original persisted `created_at`.
Trusted application callers can explicitly invoke
`store.cleanup_expired(now=aware_datetime)` (or omit `now` to use current UTC).
Cleanup deletes provably expired cases regardless of memory-reuse consent;
invalid or timezone-naive legacy creation timestamps remain stored. Cleanup
has a standalone command and an optional daily scheduler example documented in
[Retention cleanup operations](docs/operations/retention-cleanup.md). No schedule
is activated by the application. Ordinary saves
preserve the original timestamp. Individual deletion and expiration cleanup
both permanently protect removed IDs against ordinary recreation, using an
ID-only SQLite tombstone table. Saves with a protected ID raise
`sqlite3.IntegrityError`; there is no public operation to clear protection.
Cleanup skips ambiguous legacy timestamps;
individual deletion follows the operator's explicit choice regardless of age.
IDs deleted before this protection was installed cannot be recovered.

## Tech Stack

- **Backend:** Python, FastAPI
- **AI/ML:** Google Gemini (via OpenAI-compatible API), RAG pipeline
- **Embeddings:** Gemini Embedding 2 (`gemini-embedding-2`)
- **Vector Store:** SQLite-backed embedding store
- **External APIs:** Tavily (web search), X API (social media)
- **Task Management:** ClickUp
- **Version Control:** Git + GitHub

## Project Structure

```
truthlens/
├── README.md
├── .env.example
├── requirements.txt
├── docs/
│   ├── requirements/        # Project charter and selection notes
│   ├── architecture/        # Current design and architecture history
│   ├── weekly-reports/      # Weekly progress reports
│   ├── evaluation/          # Evaluation plans, datasets, results, and analysis
│   ├── testing/             # Test plans and results
│   ├── tools/               # Tool catalogue
│   └── operations/          # Retention and cleanup operations
├── prompts/                 # Prompt definitions and registry
├── knowledge/               # Corpus sources and provenance metadata
├── src/                     # Application packages and entry points
├── tests/                   # Automated tests (currently under unit/)
├── scripts/                 # Corpus, evaluation, and development utilities
└── evidence/
    ├── evaluation/          # Evaluation evidence
    ├── traces/              # Agent execution traces
    ├── screenshots/         # Screenshot evidence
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

Sources optionally carry a `[{metadata ... }]` header (title, org, URL, tier, ...). It's stripped before indexing and stored with the embeddings so results trace back to their source — the indexer prompts for any missing required keys. Converted sources under `knowledge/processed/` are grounded from `knowledge/corpus/Corpus_Source_Register.csv` instead (matched by filename prefix). See `knowledge/corpus/README.md`.

By default the indexer scans the whole `knowledge/` tree (`corpus/` + `processed/`); `raw/` holds original html/pdf downloads with no markdown, so it is skipped.

### Run

```bash
# Verify a claim from the CLI
python -m src "Uganda is one of the largest coffee producers in Africa"

# Ask before the run saves its result (any side-effecting tool)
python -m src --approve-tools "Uganda is one of the largest coffee producers in Africa"

# Start the HTTP API — interactive docs at http://localhost:8000/docs
python -m src --serve --reload

# Run the MCP server locally over stdio
python -m src --mcp
```

### Run the MCP server over HTTP

A hosted MCP client cannot speak stdio, so the same read-only server can be
served over MCP Streamable HTTP:

```bash
# Local HTTP endpoint at http://localhost:8000/mcp (health at /health)
MCP_API_KEY=dev-secret python -m src --mcp --mcp-transport streamable-http

# A public deployment must bind the platform's port
MCP_API_KEY="$MCP_API_KEY" python -m src --mcp \
  --mcp-transport streamable-http --host 0.0.0.0 --port "${PORT:-8000}"
```

When `MCP_API_KEY` is set, clients must send
`Authorization: Bearer <token>`. Without it the endpoint is public — fine for
a short local test, not for a URL that holds a paid model key. See
[Deploying the MCP server on Render](docs/operations/render-deployment.md)
for the Render service settings and client configuration.

### Human approval

Saving a finished investigation is the pipeline's one side-effecting step, so it can run behind a
consent gate. Set `TOOL_APPROVAL_REQUIRED=true` (or pass `--approve-tools` / `--no-approve-tools`
per run):

- **CLI:** the run pauses at the end and asks before writing. Answer `n` and the verdict is still
  returned — only the save is skipped.
- **HTTP API:** nobody can be prompted, so the gate assumes approval and the write proceeds.

The question framework behind it (`YES_NO`, numbered `CHOICE`, and free-text `TEXT`, each parsed
and re-prompted on bad input) lives in `src/domain/interaction.py` and
`src/infrastructure/user_interaction.py`. Try it end to end:

```bash
python scripts/demo_user_interaction.py
```

## Contributing

Thanks for contributing! This project follows a feature-branch workflow with pull requests. All work lands on the `develop` branch and is reviewed before merging.

```bash
# 1. Clone the repository
git clone https://github.com/frankogenrwoth/truthlens.git
cd truthlens

# 2. Sync develop and create a feature branch
git checkout develop
git pull origin develop
git checkout -b feature/your-feature-name

# 3. Work, staging only the files you intend to commit
git add <files>
git commit -m "Describe what and why"

# 4. Push the branch and open a pull request into develop
git push -u origin feature/your-feature-name
```

Then open a PR on GitHub: **Pull requests → New pull request → compare `feature/your-feature-name` into `develop`**. In the PR description, summarize the change, why, and any testing done.

Guidelines:

- Keep commits small and focused; one logical change per commit.
- Follow the existing project structure and conventions (see `src/` layering and `docs/architecture`).
- Test your change locally before opening a PR (mock mode is your friend).
- Never commit secrets or `.env` files.
- Push frequently and update the PR description as the branch evolves.

Branch naming: use `feature/...` for new work, and `fix/...` for bug fixes.

## Team

| Role | Member |
|---|---|
| Project/Requirements Lead | TBD |
| Application/Integration Lead | TBD |
| AI Engineering Lead | TBD |
| Quality/Security Lead | TBD |
| DevOps/Documentation Lead | TBD |

## Academic Integrity

This project uses AI tools as part of the BSE4104 curriculum. All AI-assisted work is reviewed, tested, and explained by team members.

## License

Academic project — not for production use.
