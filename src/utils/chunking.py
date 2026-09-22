"""Chunking strategy for the corpus indexing pipeline (Task 12.2 owner).

Task 12.2 in docs/capstone_task_breakdown.md owns the real chunking
strategy. Until then this stub returns the whole document as a single
chunk so the indexing pipeline (scripts/index_corpus.py) can be built
and verified end-to-end.

The function itself owns the chunking behaviour: it takes a document
string and returns chunk strings, with no size/overlap knobs exposed to
callers — the chosen strategy (chunk size, overlap, boundaries) lives
here so the pipeline only ever calls `chunk_markdown(text)`.
"""

from __future__ import annotations


def chunk_markdown(text: str) -> list[str]:
    """Return `text` split into chunks in reading order.

    # TODO(task 12.2): replace the placeholder with a real heading-aware,
    # token-based chunking strategy. Suggestions:
    #   - target ~512 tokens per chunk with ~50 tokens of overlap between
    #     adjacent chunks (CHUNK_SIZE=512 / CHUNK_OVERLAP=50 in .env.example),
    #     respecting the gemini-embedding-2 8,192-token input limit;
    #   - keep headings with the chunk that follows them so each chunk
    #     carries its section context (return "heading_path" via the chunk
    #     or keep the heading text prepended);
    #   - split on paragraph/sentence boundaries before hitting the token
    #     limit, never mid-word;
    #   - the pipeline embeds and stores each returned string verbatim, so
    #     return chunks without truncation or tokenization leakage.

    Placeholder: returns the whole document as a single chunk so the
    pipeline can be exercised in isolation.
    """
    return [text] if text.strip() else []