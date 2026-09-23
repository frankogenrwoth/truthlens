"""Source metadata headers for corpus markdown files.

Each corpus source may begin with a metadata header describing the document.
The header is delimited so every consumer of the document text can strip it
before chunking, embedding, or passage retrieval:

    [{metadata
    source_id: coffee_exports
    title: Coffee Exports in Uganda
    source_org: Uganda Coffee Development Authority
    }]

The block must be the first content in the file and is ignored by the
indexing pipeline and every other reader of the document. On indexing, the
header is parsed into the vector store's `sources` table so every embedding
can be traced back to its source metadata and original text.

Metadata items (mirror `knowledge/corpus/Corpus_Source_Register.csv`)
---------------------------------------------------------------------

Required:

- ``source_id``      stable identifier for the source (maps to the CSV Doc ID)
- ``title``          human-readable document title
- ``source_org``     organisation that published/owns the source
- ``source_url``     URL or local path of the original material
- ``published``      publication date (free-form, e.g. ``2026-06-30``)
- ``document_type``  kind of document (e.g. ``official notice``,
                     ``press statement``, ``reference summary``)
- ``corpus_area``    domain the source belongs to (e.g. ``education``,
                     ``economy``, ``geography``, ``national statistics``)
- ``rag_role``       retrieval purpose, mirrors the CSV RAG Role
                     (e.g. ``current evidence``, ``baseline evidence``,
                     ``refuting evidence``)

Optional:

- ``credibility_tier``    CSV Credibility Tier, e.g. ``tier-1-official-primary``
- ``selection_rationale`` why the source was selected for the corpus
- ``related_doc_id``      Doc ID of a related/conflicting source

During indexing, the `IndexCorpusUseCase` prompts (via the injected
`MetadataPrompter` port) for any *required* key that is missing and writes the
completed header back into the source file. The authoritative required-key
set lives in `src.application.interfaces.REQUIRED_METADATA_KEYS`.
"""

from __future__ import annotations

_METADATA_START = "[{metadata"
_METADATA_END = "}]"

# Documents that manage the corpus itself, not retrievable sources.
NON_SOURCE_FILES = {"README.md", "source_register.md"}


def parse_metadata(text: str) -> tuple[dict[str, str], str]:
    """Return (metadata, body) from a leading `[{metadata ... }]` header.

    When the header is absent or malformed, returns `({}, text)` unchanged so
    files without metadata are never altered.
    """
    content = text.lstrip()
    if not content.startswith(_METADATA_START):
        return {}, text

    lines = content.splitlines()
    close_index = _find_close(lines)
    if close_index is None:
        return {}, text

    metadata: dict[str, str] = {}
    for line in lines[1:close_index]:
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        if key:
            metadata[key] = value.strip()

    body = "\n".join(lines[close_index + 1 :])
    return metadata, body


def strip_metadata(text: str) -> str:
    """Return `text` with the leading metadata header removed."""
    _, body = parse_metadata(text)
    return body


def format_metadata_header(metadata: dict[str, str]) -> str:
    """Render a metadata dict as a `[{metadata ... }]` header block."""
    lines = [_METADATA_START]
    lines.extend(f"{key}: {metadata[key]}" for key in metadata)
    lines.append(_METADATA_END)
    return "\n".join(lines)


def set_metadata_header(text: str, metadata: dict[str, str]) -> str:
    """Return `text` with its header replaced by (or prepended with) `metadata`.

    When `metadata` is empty the text is returned unchanged. A document that
    already has a `[{metadata ... }]` header gets it rewritten; otherwise the
    header is inserted at the top.
    """
    if not metadata:
        return text
    _, body = parse_metadata(text)
    body = body.strip("\n")
    return format_metadata_header(metadata) + "\n\n" + body


def _find_close(lines: list[str]) -> int | None:
    for index, line in enumerate(lines):
        if index > 0 and line.strip() == _METADATA_END:
            return index
    return None


__all__ = [
    "NON_SOURCE_FILES",
    "format_metadata_header",
    "parse_metadata",
    "set_metadata_header",
    "strip_metadata",
]
