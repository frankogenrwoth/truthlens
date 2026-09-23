"""Heading-aware chunking for the corpus indexing pipeline.

The processed markdown files are not clean article bodies. They often include
repeated site navigation, title duplication, and post metadata. This chunker
strips those boilerplate blocks and then splits the remaining content by
section heading and paragraph boundaries so each returned chunk keeps a
coherent article segment.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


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


def _looks_like_navigation(line: str) -> bool:
    text = re.sub(r"\s+", " ", line.strip())
    if not text:
        return False

    normalized = text.upper().strip("-:•*# ")
    if not normalized:
        return False

    if normalized.startswith("HTTP") or normalized.startswith("WWW"):
        return True

    if normalized in _NAVIGATION_TOKENS:
        return True

    if normalized.startswith("THE BOARD"):
        return True

    if normalized.startswith("DIRECTORATE OF"):
        return True

    if normalized.startswith("REGISTRATION") or normalized.startswith("ASSESSMENT"):
        return True

    return False


def _strip_boilerplate(markdown: str) -> str:
    """Remove repeated navigation, footer, and metadata boilerplate."""
    cleaned_lines: list[str] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue

        if _looks_like_navigation(stripped):
            continue

        if stripped.startswith("Author:") or stripped.startswith("Published"):
            continue

        cleaned_lines.append(stripped)

    text = "\n".join(cleaned_lines).strip()
    if not text:
        return ""

    # Remove duplicate repeated header/footer chunks that show up in multiple
    # iterations in the source HTML conversion.
    return re.sub(r"\n{3,}", "\n\n", text)


def _split_sections(markdown: str) -> list[str]:
    sections: list[tuple[str, list[str]]] = []
    current_heading = ""
    current_lines: list[str] = []

    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped:
            if current_lines:
                current_lines.append("")
            continue

        heading_match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading_match:
            if current_lines or current_heading:
                sections.append((current_heading, current_lines))
            current_heading = heading_match.group(2).strip()
            current_lines = []
            continue

        if current_heading:
            current_lines.append(stripped)
        else:
            current_lines.append(stripped)

    if current_lines or current_heading:
        sections.append((current_heading, current_lines))

    output: list[str] = []
    for heading, lines in sections:
        body = "\n".join(line for line in lines if line.strip()).strip()
        if not body:
            continue

        if heading:
            body = f"## {heading}\n\n{body}"
        output.append(body)

    return output


def _chunk_section(section: str, *, max_words: int = 220) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", section) if p.strip()]
    if not paragraphs:
        return []

    chunks: list[str] = []
    current: list[str] = []
    current_words = 0

    for paragraph in paragraphs:
        paragraph_words = len(re.findall(r"\b\w+\b", paragraph))
        if current and current_words + paragraph_words > max_words:
            chunks.append("\n\n".join(current).strip())
            current = [paragraph]
            current_words = paragraph_words
        else:
            current.append(paragraph)
            current_words += paragraph_words

    if current:
        chunks.append("\n\n".join(current).strip())

    return [chunk for chunk in chunks if chunk.strip()]


def chunk_markdown(text: str) -> list[str]:
    """Split markdown into meaningful, heading-aware chunks in reading order."""
    cleaned = _strip_boilerplate(text)
    if not cleaned:
        return []

    sections = _split_sections(cleaned)
    if not sections:
        return [cleaned]

    chunks: list[str] = []
    for section in sections:
        chunks.extend(_chunk_section(section))

    if not chunks:
        return [cleaned]

    # Keep very short documents as a single chunk without splitting them apart.
    return chunks


def export_chunks_json(chunks: list[str], output_path: str | Path) -> Path:
    """Write chunk strings to JSON and return the file path."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


__all__ = ["chunk_markdown", "export_chunks_json"]