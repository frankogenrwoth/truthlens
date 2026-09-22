# Corpus

Default drop-in location for the controlled knowledge base (Task 11.2:
"Collect and organize corpus").

## Layout

- Place source documents as markdown files here, organised into topic
  subdirectories if it helps. Subdirectories are walked recursively.
- The indexer (`scripts/index_corpus.py`, Task 12.3) treats every `*.md`
  file under this directory as one source document. Relative paths are the
  `source` identifiers recorded in `embeddings.db`.
- A sample set of documents lives here so `python scripts/index_corpus.py --mock`
  can be smoke-tested end-to-end; delete them when the real corpus lands.

## Conventions

- Keep documents public / team-authored (see `docs/capstone_task_breakdown.md`
  Task 11.5 and the knowledge register).
- Track per-document provenance in the Corpus/Source register (Task 11.4).