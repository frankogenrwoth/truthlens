# Source Code

TruthLens application source code.

## Structure (to be implemented)

```
src/
├── main.py                 # FastAPI application entry point
├── config.py               # Configuration and settings
├── models/                 # Data models and schemas
├── services/               # Business logic
│   ├── claim_analyzer.py   # Claim analysis and classification
│   ├── retriever.py        # RAG retrieval pipeline
│   ├── search.py           # External search tools (Tavily, X API)
│   ├── evidence.py         # Evidence comparison and assessment
│   └── verdict.py          # Verdict generation
├── agent/                  # Agent orchestrator
│   ├── orchestrator.py     # Main agent loop
│   ├── tools.py            # Tool definitions and execution
│   └── state.py            # Workflow state management
├── memory/                 # Investigation history and persistence
├── api/                    # API route handlers
└── utils/                  # Shared utilities
```
