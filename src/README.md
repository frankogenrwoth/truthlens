# Source Code

TruthLens is implemented as a layered Python application. `main.py` provides
the CLI and FastAPI entry points; `container.py` wires the configured
implementations into the application.

## Directory structure

```text
src/
├── adapters/
│   └── api/                 # HTTP routes and request/response schemas
├── application/
│   └── usecases/            # Claim analysis and corpus indexing use cases
├── domain/                  # Investigation models, policies, permissions, and interaction types
├── infrastructure/
│   └── pipeline/            # LangGraph workflow, nodes, and agent tools
└── utils/                   # Shared chunking and metadata helpers
```

Top-level modules provide configuration (`config.py`), dependency wiring
(`container.py`), application entry points (`main.py`, `__main__.py`), and the
standalone retention cleanup command (`cleanup_investigations.py`).

## Application layers

- **Domain** defines investigation and verdict models, retrieval modes,
  permissions, policies, memory matching, and user interaction types.
- **Application** defines ports and use cases. The claim-analysis use case
  coordinates investigation, while the indexing use case prepares corpus
  content.
- **Infrastructure** implements model and embedding clients, search, corpus
  access, SQLite persistence, prompt loading, approval and user interaction,
  and the LangGraph investigation pipeline.
- **Adapters** translate between application concepts and integrations such as
  LangChain text types, graph execution, tools, and the FastAPI interface.

At startup, `main.py` loads settings and `container.py` wires the selected
implementations. The API or CLI invokes the application use case, which runs
the pipeline using domain types and infrastructure services. The pipeline
retrieves evidence through its permitted tools, forms a verdict, and can save
the investigation through the configured persistence and approval components.
