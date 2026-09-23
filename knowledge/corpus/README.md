# TruthLens Corpus

This corpus is the approved evidence base for the TruthLens claim-verification system.

Status: active
Purpose: support grounding, retrieval, and evaluation for claim checking and misinformation analysis
Use: internal capstone development only

Rules:

- use only public or team-approved reference material
- record provenance for every source
- clearly label any fact that is approximate or uncertain
- keep the source-of-truth metadata in the CSV register and update the local files as needed

Source of truth:

- [Corpus_Source_Register.csv](Corpus_Source_Register.csv)

The csv register tracks the approved sources, metadata, credibility tier, corpus area, and retrieval purpose for each document. Placeholder source summaries have been removed and replaced with the actual source inventory now used by the project.

## Source metadata headers

Every corpus source file may begin with a `[{metadata ... }]` header that
describes the document. The block must be the first content in the file and
is **ignored by indexing and every other reader** — it is never chunked,
embedded, or returned in retrieval results.

```markdown
[{metadata
source_id: coffee_exports
title: Coffee Exports in Uganda
source_org: Uganda Coffee Development Authority
source_url: https://example.org/coffee_exports
published: 2026
document_type: reference summary
corpus_area: economy
rag_role: current evidence
}]
```

On indexing, the header is parsed and stored in the vector store's `sources`
table so every embedding points back to both the source metadata and the
original document text.

| Item | Required | Meaning |
| --- | --- | --- |
| `source_id` | yes | stable identifier (maps to CSV Doc ID) |
| `title` | yes | document title |
| `source_org` | yes | publishing organisation |
| `source_url` | yes | URL / local path of the original material |
| `published` | yes | publication date (free-form) |
| `document_type` | yes | e.g. `official notice`, `press statement`, `reference summary` |
| `corpus_area` | yes | domain, e.g. `education`, `economy`, `national statistics` |
| `rag_role` | yes | retrieval purpose (mirrors CSV RAG Role) |
| `credibility_tier` | opt | e.g. `tier-1-official-primary` |
| `selection_rationale` | opt | why the source was selected |
| `related_doc_id` | opt | Doc ID of a related/conflicting source |

The canonical field reference lives in `src/utils/metadata.py`.
