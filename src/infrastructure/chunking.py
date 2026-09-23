"""Chunking ports for the indexing pipeline.

`MarkdownChunker` implements the `Chunker` port by delegating to the shared
heading-aware chunker in `src.utils.chunking`, which the application layer
must not import directly.
"""

from __future__ import annotations

from src.application.interfaces import Chunker
from src.utils.chunking import chunk_markdown
from src.utils.metadata import strip_metadata


class MarkdownChunker:
    """Splits markdown text into heading-aware, embeddable chunks.

    Any leading `[{metadata ... }]` header is stripped before chunking so the
    metadata never reaches the vector store (defensive; readers already strip
    it when loading documents).
    """

    def chunk(self, text: str) -> list[str]:
        return chunk_markdown(strip_metadata(text))
