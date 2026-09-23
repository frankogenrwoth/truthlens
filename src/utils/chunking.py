"""Heading-aware chunking for the TruthLens corpus indexing pipeline.

The processed Markdown files may contain website boilerplate such as navigation
items, duplicated page elements, and post metadata. This module removes known
boilerplate conservatively, preserves Markdown heading context, and splits
documents into coherent chunks suitable for embedding and retrieval.

Public contract:
    chunk_markdown(text: str) -> list[str]

The indexing pipeline depends only on that contract.
"""

from __future__ import annotations

import re


# ---------------------------------------------------------------------------
# Chunking configuration
# ---------------------------------------------------------------------------

TARGET_TOKENS = 512
CHUNK_OVERLAP_TOKENS = 50

# Rough approximation used without adding a tokenizer dependency.
# English prose is commonly around 1.2-1.5 tokens per word.
TOKENS_PER_WORD = 1.3

TARGET_WORDS = int(TARGET_TOKENS / TOKENS_PER_WORD)
OVERLAP_WORDS = int(CHUNK_OVERLAP_TOKENS / TOKENS_PER_WORD)


# ---------------------------------------------------------------------------
# Known website boilerplate
# ---------------------------------------------------------------------------

_NAVIGATION_TOKENS = {
    "HOME",
    "ABOUT US",
    "DIRECTORATES",
    "SERVICES",
    "MEDIA CENTRE",
    "PUBLICATIONS",
    "NEWS",
    "OUR GALLERIES",
    "CONTACT US",
    "SHARE THIS",
    "POST NAVIGATION",
    "PREVIOUS POST",
    "NEXT POST",
    "THE BOARD",
    "WHO WE ARE",
    "OFFICE OF THE EXECUTIVE DIRECTOR",
    "REGISTERATION OF CANDIDATES",
    "REGISTRATION OF CANDIDATES",
    "ASSESSMENT OF CANDIDATES",
    "AWARD OF CERTIFICATES",
    "VERIFICATION OF RESULTS",
    "VALIDATION OF EXAM CENTRES",
    "EQUATING OF FOREIGN RESULTS",
    "RESEARCH AND PUBLICATIONS",
    "DIRECTORATE OF EXAMINATIONS",
    "DIRECTORATE OF HUMAN RESOURCES AND ADMINISTRATION",
    "DIRECTORATE OF FINANCE PROJECTS AND PLANNING",
    "DIRECTORATE OF TECHNOLOGY & REPROGRAPHICS",
    "DIRECTORATE OF RESEARCH AND DEVELOPMENT",
}


def _word_count(text: str) -> int:
    """Return an approximate word count for chunk-size decisions."""
    return len(re.findall(r"\b\w+\b", text))


def _looks_like_navigation(line: str) -> bool:
    """Return True only for known navigation/boilerplate lines."""
    text = re.sub(r"\s+", " ", line.strip())

    if not text:
        return False

    normalized = text.upper().strip("-:•*# ")

    if not normalized:
        return False

    # Exact matching is intentional. Broad startswith rules can accidentally
    # remove legitimate evidence from government/institutional documents.
    return normalized in _NAVIGATION_TOKENS


def _strip_boilerplate(markdown: str) -> str:
    """Remove known navigation and metadata while preserving source content."""
    cleaned_lines: list[str] = []

    for line in markdown.splitlines():
        stripped = line.strip()

        if not stripped:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue

        if _looks_like_navigation(stripped):
            continue

        # Remove common webpage metadata only when it clearly appears as a
        # metadata label.
        if re.match(r"^Author:\s*", stripped, flags=re.IGNORECASE):
            continue

        if re.match(r"^Published:\s*", stripped, flags=re.IGNORECASE):
            continue

        cleaned_lines.append(stripped)

    text = "\n".join(cleaned_lines).strip()

    if not text:
        return ""

    return re.sub(r"\n{3,}", "\n\n", text)


# ---------------------------------------------------------------------------
# Markdown structure
# ---------------------------------------------------------------------------

def _split_sections(markdown: str) -> list[tuple[str, str]]:
    """Split Markdown into heading-aware sections in reading order.

    Each result is:
        (heading_context, section_body)

    The most recent Markdown heading is retained so that chunks generated from
    the section can carry that context.
    """
    sections: list[tuple[str, str]] = []

    current_heading = ""
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_lines

        body = "\n".join(current_lines).strip()

        if body:
            sections.append((current_heading, body))

        current_lines = []

    for line in markdown.splitlines():
        stripped = line.strip()

        heading_match = re.match(r"^(#{1,6})\s+(.+)$", stripped)

        if heading_match:
            flush()

            hashes = heading_match.group(1)
            heading_text = heading_match.group(2).strip()

            # Preserve the original Markdown heading level.
            current_heading = f"{hashes} {heading_text}"
            continue

        current_lines.append(line)

    flush()

    return sections


# ---------------------------------------------------------------------------
# Sentence and oversized-text handling
# ---------------------------------------------------------------------------

def _split_sentences(text: str) -> list[str]:
    """Split prose conservatively on sentence boundaries."""
    text = re.sub(r"\s+", " ", text.strip())

    if not text:
        return []

    sentences = re.split(
        r"(?<=[.!?])\s+(?=[A-Z0-9\"'“‘(])",
        text,
    )

    return [sentence.strip() for sentence in sentences if sentence.strip()]


def _split_oversized_text(
    text: str,
    *,
    max_words: int = TARGET_WORDS,
) -> list[str]:
    """Split text that is too large to fit naturally into one chunk.

    Sentence boundaries are preferred. If a single sentence itself exceeds
    the limit, it is split safely at word boundaries.
    """
    if _word_count(text) <= max_words:
        return [text.strip()]

    sentences = _split_sentences(text)

    pieces: list[str] = []
    current: list[str] = []
    current_words = 0

    for sentence in sentences:
        sentence_words = _word_count(sentence)

        # Extremely long sentence: fall back to word boundaries.
        if sentence_words > max_words:
            if current:
                pieces.append(" ".join(current).strip())
                current = []
                current_words = 0

            words = sentence.split()

            for start in range(0, len(words), max_words):
                piece = " ".join(words[start:start + max_words]).strip()

                if piece:
                    pieces.append(piece)

            continue

        if current and current_words + sentence_words > max_words:
            pieces.append(" ".join(current).strip())
            current = [sentence]
            current_words = sentence_words
        else:
            current.append(sentence)
            current_words += sentence_words

    if current:
        pieces.append(" ".join(current).strip())

    return [piece for piece in pieces if piece]


# ---------------------------------------------------------------------------
# Overlap
# ---------------------------------------------------------------------------

def _tail_words(text: str, word_count: int) -> str:
    """Return approximately the final `word_count` words from text."""
    if word_count <= 0:
        return ""

    words = text.split()

    if len(words) <= word_count:
        return text.strip()

    return " ".join(words[-word_count:]).strip()


def _apply_overlap(
    chunks: list[str],
    *,
    overlap_words: int = OVERLAP_WORDS,
) -> list[str]:
    """Add bounded context from each previous chunk to the next chunk."""
    if len(chunks) <= 1 or overlap_words <= 0:
        return chunks

    output = [chunks[0]]

    for index in range(1, len(chunks)):
        previous_tail = _tail_words(chunks[index - 1], overlap_words)
        current = chunks[index].strip()

        if previous_tail:
            current = f"{previous_tail}\n\n{current}"

        output.append(current)

    return output


# ---------------------------------------------------------------------------
# Section chunking
# ---------------------------------------------------------------------------

def _chunk_section(
    heading: str,
    body: str,
    *,
    max_words: int = TARGET_WORDS,
    overlap_words: int = OVERLAP_WORDS,
) -> list[str]:
    """Split one Markdown section while retaining its heading context."""
    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", body)
        if paragraph.strip()
    ]

    if not paragraphs:
        return []

    # First ensure that no individual paragraph exceeds the target.
    units: list[str] = []

    for paragraph in paragraphs:
        if _word_count(paragraph) > max_words:
            units.extend(
                _split_oversized_text(
                    paragraph,
                    max_words=max_words,
                )
            )
        else:
            units.append(paragraph)

    raw_chunks: list[str] = []
    current: list[str] = []
    current_words = 0

    for unit in units:
        unit_words = _word_count(unit)

        if current and current_words + unit_words > max_words:
            raw_chunks.append("\n\n".join(current).strip())
            current = [unit]
            current_words = unit_words
        else:
            current.append(unit)
            current_words += unit_words

    if current:
        raw_chunks.append("\n\n".join(current).strip())

    raw_chunks = _apply_overlap(
        raw_chunks,
        overlap_words=overlap_words,
    )

    # Every chunk receives its section heading so that the embedding retains
    # the context even when a long section produces several chunks.
    output: list[str] = []

    for chunk in raw_chunks:
        if heading:
            chunk = f"{heading}\n\n{chunk}"

        chunk = chunk.strip()

        if chunk:
            output.append(chunk)

    return output


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def chunk_markdown(text: str) -> list[str]:
    """Split Markdown into coherent chunks in original reading order.

    Strategy:
      1. Remove known webpage boilerplate conservatively.
      2. Split content using Markdown headings.
      3. Preserve the heading with every resulting chunk.
      4. Prefer paragraph boundaries.
      5. Split oversized paragraphs at sentence boundaries.
      6. Fall back to word boundaries for unusually long sentences.
      7. Target approximately 512 tokens per chunk.
      8. Carry approximately 50 tokens of overlap between adjacent chunks.

    Returns:
        A list of chunk strings suitable for `client.embed_many(chunks)`.
    """
    if not text or not text.strip():
        return []

    cleaned = _strip_boilerplate(text)

    if not cleaned:
        return []

    sections = _split_sections(cleaned)

    if not sections:
        return [cleaned]

    chunks: list[str] = []

    for heading, body in sections:
        section_chunks = _chunk_section(
            heading,
            body,
        )
        chunks.extend(section_chunks)

    return chunks if chunks else [cleaned]


__all__ = ["chunk_markdown"]