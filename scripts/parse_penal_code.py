#!/usr/bin/env python3
"""Parse a raw Laws.Africa / ULII PDF text dump into structured Markdown.

The Penal Code Act dump in ``knowledge/corpus/legislations/`` is the output of a PDF
text extractor, not Markdown. It has:

* a 20-line PDF cover sheet (Laws.Africa boilerplate, FRBR URI, licence),
* a table of contents with dot leaders and page numbers,
* a second copy of the real front matter (commencement, version, amendments),
* a body where every paragraph is hard-wrapped at ~100 columns and indented
  by exactly five spaces,
* running headers (``Penal Code Act (Chapter 120) Uganda``) and footers
  (``By Laws.Africa and contributors...  12``) repeated on every page,
* bare roman page numbers left behind by the two-column layout,
* chapters whose number and title sit on two separate lines, and in the last
  five chapters a two-column layout that merged the chapter title into the
  first section heading,
* inline section numbers that were swallowed by the column break, e.g.
  ``...imprisonment for seven years. 382. Falsely acknowledging deeds``.

This script rebuilds all of that as clean Markdown matching the house style
used by ``knowledge/corpus/legislations/employments_act.md``:

    # Penal Code Act
    ## Chapter 120
    ## Chapter I – Preliminary
    ### 1. Interpretation
    **(1)** Text of the subsection.
    - **(a)** Text of the lettered item.
      - **(i)** Text of the roman-numeral item.
    **"term"** means something.

Usage
-----
    python scripts/parse_penal_code.py knowledge/corpus/legislations/penal_code_act.md
    python scripts/parse_penal_code.py <file> --check
    python scripts/parse_penal_code.py <file> --no-backup
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

# Running header / footer, present on every page of the dump. In the last few
# chapters the header is fused onto the front of a real line of text, so it is
# stripped as a prefix as well as matched whole.
RUNNING_HEADER_RE = re.compile(r"^\s*Penal Code Act \(Chapter \d+\)\s+Uganda\s*$")
RUNNING_HEADER_INLINE_RE = re.compile(r"^\s*Penal Code Act \(Chapter \d+\)\s+Uganda\s+")
RUNNING_FOOTER_RE = re.compile(
    r"^\s*By Laws\.Africa and contributors\.\s*Licensed under CC-BY\..*$"
)
# A horizontal rule left behind by the PDF page break.
RULE_RE = re.compile(r"^\s*-{3,}\s*$")
# A redaction marker used in place of omitted text. The extractor also left
# stray Markdown emphasis characters next to the asterisks, e.g. "**_" / "_**".
REDACTION_RE = re.compile(r"^[*_]+$")

# A repealed chapter or section, which the extractor printed as
# "[section 377 repealed by section 99(1) of Act 17 of 2010] 377. ***".
REPEAL_BLOCK_RE = re.compile(
    r"^\[(?P<note>[^\]]+)\]\s*(?P<num>\d+[A-Z]?)?\s*\.?\s*(?P<redact>[*_]+)?\s*$"
)
# The same two-column artefact as REPEAL_BLOCK_RE, but where the *next*
# section's number was pushed onto the end of this note, e.g.
# "[section 377 repealed by ...] 378. ***".
REPEAL_FUSED_RE = re.compile(
    r"^(?P<note>\[section [^\]]+\])\s+(?P<num>\d+[A-Z]?)\.\s*(?P<redact>[*_]+)\s*$"
)

# A bare page number left in the text, e.g. "xiv", "377", "88".
BARE_PAGE_RE = re.compile(r"^\s*([ivxlcdm]{1,7}|\d{1,3})\s*$", re.IGNORECASE)

# Table-of-contents line: "1. General rule of construction .... 1"
TOC_LINE_RE = re.compile(r"^\s*(Chapter\s+[IVXLC]+\s*[\u2013\u2014-].*|\d+[A-Z]?\.)\s*.*?\.{4,}\s*\d+\s*$")

# Real front matter lines.
FRONT_ACT_RE = re.compile(r"^\s*Penal Code Act\s*$")
FRONT_CHAPTER_RE = re.compile(r"^\s*Chapter (\d+)\s*$")
FRONT_COMmenCED_RE = re.compile(r"^\s*Commenced on (.+?)\s*$", re.IGNORECASE)
FRONT_UGANDA_RE = re.compile(r"^\s*Uganda\s*$")
LONG_TITLE_RE = re.compile(r"^\s*(An Act|AN ACT)\b")

# Body structure.
CHAPTER_NUM_RE = re.compile(r"^\s*Chapter ([IVXLC]+)\s*$")
SECTION_HEAD_RE = re.compile(r"^(\d+[A-Z]?)\.\s+(\S.*)$")
# A section number that the two-column layout pushed into the middle of a
# paragraph, e.g. "... seven years. 382. Falsely acknowledging deeds".
INLINE_SECTION_RE = re.compile(r"(?<=[\.;:\u201d\"])\s+(\d{2,4}[A-Z]?)\.\s+([A-Z][^\n]{2,120}?)(?=\s+[A-Z(]|$)")

# Markers, in all the shapes the extractor produced.
MARKER_RE = re.compile(r"^\((?P<m>\d+[A-Z]?|[a-z]{1,2}|[ivxlcdm]{1,6}|[A-Z])\)")

# A repealed-section annotation.
REPEALED_RE = re.compile(r"^\[.*\]$")

# Curly punctuation produced by the extractor.
QUOTE_MAP = {
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u00a0": " ",
    "\ufeff": "",
}

# The house style uses a straight double quote for defined terms. A term may be
# several quoted words, e.g. "night" or "nighttime" means ...
TERM_RE = re.compile(
    r'^(?P<term>"[^"]{1,160}"(?:\s+or\s+"[^"]{1,160}")*)'
    r'\s*,\s*(?P<rest>(?:means|includes|has|is|refers)\b.*)$'
)
# A continuation line that opens with a bare quoted term whose defining verb
# is not adjacent, e.g. "knowingly", used in connection with ... , implies ...
# The verb is the first of these words appearing after the quoted term.
LOOSE_VERBS = (
    "means",
    "includes",
    "has",
    "is",
    "refers",
    "denotes",
    "implies",
    "include",
    "consists",
    "applies",
)
LOOSE_TERM_RE = re.compile(
    r'^(?P<term>"[^"]{1,160}"(?:\s+(?:and|or)\s+"[^"]{1,160}")*)'
    r",?\s+(?P<rest>[^;.]*?\b(?:" + "|".join(LOOSE_VERBS) + r")\b.*)$"
)


# A document that has already been parsed carries chapter headings and no
# table-of-contents dot leaders.
STRUCTURED_RE = re.compile(r"^## Chapter [IVXLC]+\b", re.MULTILINE)


def marker_kind(marker: str) -> str:
    """Classify a marker as numeric, alphabetic, roman or upper-case."""
    if marker[0].isdigit():
        return "num"
    if marker.isupper():
        return "upper"
    # "i" is a roman numeral here, not the first lettered item: a lettered
    # list in this Code runs (a), (b), ... and a roman list runs (i), (ii).
    if re.fullmatch(r"[ivxlcdm]+", marker.lower()):
        return "roman"
    return "alpha"


# ---------------------------------------------------------------------------
# Stage 1: strip the PDF scaffolding
# ---------------------------------------------------------------------------


def strip_scaffolding(lines: list[str]) -> list[str]:
    """Remove the cover sheet, the table of contents and the running matter.

    The body proper begins at the *second* front-matter block, which starts
    with a bare ``Uganda`` line followed by ``Penal Code Act``.
    """
    # Locate the start of the real front matter: the last standalone "Uganda"
    # line that is immediately followed by the bare act title.
    start = None
    for i in range(len(lines) - 1):
        if FRONT_UGANDA_RE.match(lines[i]) and FRONT_ACT_RE.match(lines[i + 1]):
            start = i
    if start is None:
        return lines

    body = lines[start:]

    kept: list[str] = []
    for line in body:
        if RUNNING_HEADER_RE.match(line) or RUNNING_FOOTER_RE.match(line):
            continue
        # The header fused onto the front of a real line: drop just the prefix.
        line = RUNNING_HEADER_INLINE_RE.sub("", line)
        if not line.strip() or RULE_RE.match(line):
            continue
        if BARE_PAGE_RE.match(line) and not REPEALED_RE.match(line.strip()):
            # A bare page number left by the two-column layout.
            continue
        if TOC_LINE_RE.match(line):
            continue
        kept.append(line)

    return kept


# ---------------------------------------------------------------------------
# Stage 2: unwrap the hard line breaks
# ---------------------------------------------------------------------------


def unwrap(lines: list[str]) -> list[str]:
    """Re-join the extractor's hard-wrapped lines into logical paragraphs.

    A line is a continuation when the previous line does not end a structural
    unit: a heading, a list marker, or a full stop outside an abbreviation.
    """
    out: list[str] = []

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()

        if not stripped:
            out.append("")
            continue

        # Structural lines stand alone.
        if (
            CHAPTER_NUM_RE.match(line)
            or SECTION_HEAD_RE.match(line)
            or FRONT_ACT_RE.match(line)
            or FRONT_CHAPTER_RE.match(line)
            or FRONT_COMmenCED_RE.match(line)
            or LONG_TITLE_RE.match(line)
            or stripped.startswith("[")
        ):
            out.append(stripped)
            continue

        # Anything else is body text: append to the current paragraph.
        if out and out[-1] and not _is_structural(out[-1]):
            out[-1] = f"{out[-1]} {stripped}"
        else:
            out.append(stripped)

    return out


def _is_structural(line: str) -> bool:
    """True when a line ends a paragraph and must not be joined to the next.

    The extractor hard-wrapped every paragraph at ~100 columns, so a line that
    ends mid-sentence is a continuation. A line ends a unit when it closes with
    sentence punctuation or a semicolon, which is how each defined term and
    each lettered item in this Code is terminated.
    """
    stripped = line.strip()
    if not stripped:
        return True
    if CHAPTER_NUM_RE.match(line) or SECTION_HEAD_RE.match(line):
        return True
    if MARKER_RE.match(stripped):
        return True
    if REPEALED_RE.match(stripped):
        return True
    return stripped[-1] in ".!?;\u201d\"':"


# ---------------------------------------------------------------------------
# Stage 3: split the two-column merges and build the document
# ---------------------------------------------------------------------------


def split_inline_sections(line: str) -> list[str]:
    """Split a paragraph where a column break swallowed the next section.

    ``"...seven years. 382. Falsely acknowledging deeds, recognisances, etc."``
    becomes two entries: the tail of section 381 and the heading of 382.
    """
    matches = list(INLINE_SECTION_RE.finditer(line))
    if not matches:
        return [line]

    out = [line[: matches[0].start()].strip()]
    for idx, m in enumerate(matches):
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(line)
        out.append(f"{m.group(1)}. {m.group(2)}{line[m.end():end]}".strip())
    return [part for part in out if part]


# A marker that opens immediately after an em dash, e.g. the tail of a
# definition that introduces a list: "...otherwise-- (i) any civil office ...".
DASH_MARKER_RE = re.compile(
    r"(?<=\u2014)\s+(?=\((?:\d+[A-Z]?|[a-z]{1,2}|[ivxlcdm]{1,6}|[A-Z])\)\s)"
)

# The two-column layout also fused consecutive list items onto one line,
# separated by the semicolon and conjunction that end the previous item,
# e.g. "... for the cheque; or (c) with intent to defraud ...". The
# conjunction stays with the item it follows, as in the house style.
FUSED_MARKER_RE = re.compile(
    r";\s+(?P<conj>(?:or|and)\s+)?(?=\((?:\d+[A-Z]?|[a-z]{1,2}|[ivxlcdm]{1,6}|[A-Z])\)\s)"
)

# A chapter title that the two-column layout pushed onto the same line as the
# first section heading, e.g. "Personation 381. Personation in general".
MERGED_CHAPTER_RE = re.compile(
    r"^(?P<title>[A-Za-z][^0-9|]*?)\s+(?P<num>\d{2,4}[A-Z]?)\.\s+(?P<rest>\S.*)$"
)

# A body opening immediately after a section heading: either a marker
# "(1) Any person who ..." or, where the marker was lost in the column break,
# the start of the body's first sentence, e.g. "... offences Any person who".
LEADING_BODY_MARKER_RE = re.compile(r"\s+(?=\((?:\d+[A-Z]?|[a-z]{1,2}|[A-Z])\)\s)")
BODY_SENTENCE_RE = re.compile(r"\s+(?=[A-Z][a-z]+(?:\s+[a-z]+){0,3}\s)")


def split_dash_markers(line: str) -> list[str]:
    """Break a line at an em dash or a semicolon that precedes a list marker.

    A conjunction captured from a fused boundary ("; or ") is carried over to
    the end of the item it terminated, matching the house style.
    """
    parts = DASH_MARKER_RE.split(line)
    out: list[str] = []
    for part in parts:
        cursor = 0
        for match in FUSED_MARKER_RE.finditer(part):
            boundary = part[cursor : match.start()]
            conj = (match.group("conj") or "").strip()
            if conj:
                boundary = f"{boundary}; {conj}"
            out.append(boundary)
            cursor = match.end()
        out.append(part[cursor:])
    return [part for part in out if part.strip()]


def split_section_and_body(rest: str) -> tuple[str, str]:
    """Separate a section heading's title from the body that follows it.

    ``"Personation in general (1) Any person who ..."`` yields the title and
    the remainder, which the caller re-queues for normal processing.
    """
    match = LEADING_BODY_MARKER_RE.search(rest)
    if match is not None:
        return rest[: match.start()].strip(), rest[match.start():].strip()

    # No marker survived the column break. The title then ends where the
    # body's first clause begins, e.g. "... offences Any person who ...".
    match = BODY_SENTENCE_RE.search(rest)
    if match is not None:
        return rest[: match.start()].strip(), rest[match.start():].strip()

    return rest.strip(), ""


def build(lines: list[str]) -> tuple[list[str], list[tuple[str, str, str]]]:
    """Build the Markdown body and a section index.

    Returns the output lines and a list of ``(number, title, chapter)`` tuples.
    """
    out: list[str] = []
    index: list[tuple[str, str, str]] = []
    chapter = ""
    # Stack of open marker kinds, used to indent nested list items.
    stack: list[str] = []
    # When set, the next chapter-number line is followed by its title.
    expect_chapter_title = False

    def blank() -> None:
        """Ensure a blank line separates the previous block from the next."""
        if out and out[-1] != "":
            out.append("")

    def bullet(text: str) -> None:
        """Emit a front-matter bullet, keeping the run tight."""
        if out and out[-1] != "" and not out[-1].startswith("- "):
            blank()
        while out and out[-1] == "":
            out.pop()
        emit(text)

    def emit(text: str) -> None:
        out.append(text)

    # Pre-expand each line into the pieces the extractor fused together:
    # swallowed section numbers, then em dashes that introduce a list.
    expanded: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        for piece in split_inline_sections(line):
            expanded.extend(split_dash_markers(piece.strip()))

    # Bodies fused onto a section heading are re-queued here and processed
    # before the next line, so they keep their place in the section.
    pending: list[str] = []
    cursor = 0

    def emit_section(number: str, heading: str, body: str) -> None:
        """Emit a section heading and re-queue any body fused onto it."""
        blank()
        emit(f"### {number}. {heading}")
        blank()
        index.append((number, heading, chapter))
        stack.clear()
        if body and not SECTION_HEAD_RE.match(body):
            pending.append(body)

    while pending or cursor < len(expanded):
        if pending:
            piece = pending.pop()
        else:
            piece = expanded[cursor]
            cursor += 1
        piece = piece.strip()
        if not piece:
            continue

        # -- front matter ------------------------------------------------
        if FRONT_UGANDA_RE.match(piece):
            if not out:
                emit("# Uganda")
                blank()
            continue

        if FRONT_ACT_RE.match(piece):
            emit("# Penal Code Act")
            blank()
            continue

        ch = FRONT_CHAPTER_RE.match(piece)
        if ch:
            emit(f"## Chapter {ch.group(1)}")
            blank()
            continue

        commenced = FRONT_COMmenCED_RE.match(piece)
        if commenced:
            bullet(f"- **Commenced on:** {commenced.group(1)}")
            continue

        if LONG_TITLE_RE.match(piece):
            blank()
            emit(f"**{piece}**")
            blank()
            continue

        # A repealed chapter or section. The extractor printed these as
        # "[section 377 repealed by ...] 378. ***", where the note belongs to
        # the section *before* the number on the same line.
        repeal = REPEAL_BLOCK_RE.match(piece) or REPEAL_FUSED_RE.match(piece)
        if repeal:
            # A repeal note standing directly under a chapter heading means
            # that chapter has no title line of its own.
            expect_chapter_title = False
            note = repeal.group("note").strip().strip("[]")
            number = repeal.groupdict().get("num")
            blank()

            if note.lower().startswith("chapter"):
                # The whole chapter is gone; mark its heading.
                for back in range(len(out) - 1, -1, -1):
                    if out[back].startswith("## Chapter"):
                        out[back] = f"{out[back]} (repealed)"
                        break
                bullet(f"- _[{note}]_")
            elif number:
                emit(f"### {number}. ***")
                index.append((number, "***", chapter))
            else:
                bullet(f"- _[{note}]_")
            blank()
            continue

        if piece.startswith("["):
            bullet(f"- _{piece.strip('[]')}_")
            continue

        # -- chapter heading ---------------------------------------------
        chap = CHAPTER_NUM_RE.match(piece)
        if chap:
            chapter = chap.group(1)
            blank()
            emit(f"## Chapter {chapter}")
            blank()
            expect_chapter_title = True
            stack.clear()
            continue

        # The line after a bare "Chapter N" is the chapter title, which the
        # two-column layout may have fused with the first section heading.
        if expect_chapter_title:
            expect_chapter_title = False
            merged = MERGED_CHAPTER_RE.match(piece)
            if merged:
                title = merged.group("title").strip().rstrip(".")
                section_title, remainder = split_section_and_body(merged.group("rest"))
                out[-2] = f"## Chapter {chapter} \u2013 {title}"
                emit_section(merged.group("num"), section_title, remainder)
            else:
                # A bare section number here means the chapter's own title was
                # redacted and the column break pushed section 379 onto it.
                sec = SECTION_HEAD_RE.match(piece)
                out[-2] = f"## Chapter {chapter} \u2013 ***"
                if sec and REDACTION_RE.match(sec.group(2)):
                    emit_section(sec.group(1), "***", "")
                elif not sec:
                    out[-2] = f"## Chapter {chapter} \u2013 {piece.rstrip('.')}"
            stack.clear()
            continue

        # -- section heading ---------------------------------------------
        sec = SECTION_HEAD_RE.match(piece)
        if sec and not MARKER_RE.match(piece):
            heading, remainder = split_section_and_body(sec.group(2))
            # A redacted title is written as the extractor's "***" marker.
            if REDACTION_RE.match(heading):
                heading = "***"
            emit_section(sec.group(1), heading, remainder)
            continue

        # -- repealed section --------------------------------------------
        if REPEALED_RE.match(piece):
            emit(f"_{piece}_")
            blank()
            continue

        # -- list marker --------------------------------------------------
        mk = MARKER_RE.match(piece)
        if mk:
            marker = mk.group("m")
            rest = piece[mk.end():].strip()
            kind = marker_kind(marker)

            if kind == "num":
                blank()
                stack.clear()
                emit(f"**({marker})** {rest}".rstrip())
            else:
                # Rewind to the nearest enclosing list item of the right kind,
                # closing any sibling items of the same level on the way.
                if kind == "alpha":
                    while stack and stack[-1] != "num":
                        stack.pop()
                else:
                    # Roman and upper-case items nest under a lettered item.
                    while stack and stack[-1] in ("roman", "upper"):
                        stack.pop()
                    while stack and stack[-1] not in ("alpha", "num"):
                        stack.pop()
                # Indent by one level only when a list item encloses this one.
                nested = bool(stack) and stack[-1] in ("alpha", "upper")
                stack.append(kind)
                # A list that opens after a paragraph is separated by a blank
                # line; consecutive items are not.
                if not nested and not (
                    out and out[-1].lstrip().startswith("- ") and not out[-1].strip()
                ):
                    if out and out[-1] != "" and not out[-1].lstrip().startswith("- "):
                        blank()
                prefix = "  " if nested else ""
                emit(f"{prefix}- **({marker})** {rest}".rstrip())
            continue

        # -- a continuation of the previous list item ---------------------
        if out and _starts_with_marker(out[-1]):
            out[-1] = f"{out[-1]} {piece}"
            continue

        # -- defined term --------------------------------------------------
        term = TERM_RE.match(piece)
        if term:
            blank()
            emit(f"**{term.group('term')}** {term.group('rest')}")
            blank()
            continue

        loose = LOOSE_TERM_RE.match(piece)
        if loose:
            blank()
            emit(f"**{loose.group('term')}** {loose.group('rest')}")
            blank()
            continue

        # A lead-in clause carries the first definition with it, e.g.
        # "unless the context otherwise requires-- "Code" means this Code;".
        lead_in = re.match(
            r"^(?P<lead>.*?\u2014)\s*(?P<term>\"[^\"]{1,160}\")\s+(?P<rest>\S.*)$", piece
        )
        if lead_in:
            blank()
            emit(lead_in.group("lead").strip())
            blank()
            emit(f"**{lead_in.group('term')}** {lead_in.group('rest')}")
            blank()
            continue

        # -- ordinary paragraph --------------------------------------------
        blank()
        emit(piece)

    return out, index


def _starts_with_marker(line: str) -> bool:
    stripped = line.strip()
    if stripped.startswith("- "):
        stripped = stripped[2:].strip()
    stripped = stripped.strip("*").strip()
    return bool(MARKER_RE.match(stripped))


# ---------------------------------------------------------------------------
# Stage 4: assemble the final document
# ---------------------------------------------------------------------------


def render(lines: list[str]) -> str:
    """Tidy spacing in the assembled document."""
    out: list[str] = []
    for line in lines:
        if not line.strip():
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(line.rstrip())

    while out and not out[0]:
        out.pop(0)
    while out and not out[-1]:
        out.pop()

    return "\n".join(out) + "\n"


def parse(text: str) -> str:
    """Run the full parse pipeline over a raw document."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for bad, good in QUOTE_MAP.items():
        text = text.replace(bad, good)

    # Already-structured input is left alone, so the script is safe to re-run.
    if STRUCTURED_RE.search(text) and not TOC_LINE_RE.search(text):
        return render(text.split("\n"))

    lines = text.split("\n")
    lines = strip_scaffolding(lines)
    lines = unwrap(lines)
    assembled, _index = build(lines)
    return render(assembled)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate(raw: str, parsed: str) -> list[str]:
    """Report structural problems found in the parsed document.

    Section numbers are never corrected automatically: this is legal text, so a
    discrepancy is surfaced for a human to confirm against the source.
    """
    problems: list[str] = []

    numbers: list[tuple[int, str]] = []
    for line in parsed.splitlines():
        match = re.match(r"^### (\d+)([A-Z]?)\. (.*)$", line)
        if match:
            numbers.append((int(match.group(1)), f"{match.group(1)}{match.group(2)}"))

    # The section numbers of a Code run in ascending order. Bisections such as
    # "129A" are inserted by amending Acts at the point the amendment took
    # effect, so they are exempt from this check.
    plain = [item for item in numbers if item[1].isdigit()]
    for (prev_int, prev), (cur_int, cur) in zip(plain, plain[1:]):
        if cur_int < prev_int:
            problems.append(
                f"section {cur} follows {prev}: out of order "
                f"(the source PDF may be misnumbered)"
            )

    # Cross-check against the table of contents, which survives in the raw text.
    toc: dict[str, str] = {}
    for line in raw.splitlines():
        entry = re.match(r"^\s*(\d+[A-Z]?)\.\s+(.+?)\s*\.{4,}\s*\d+\s*$", line)
        if entry:
            toc[entry.group(1)] = entry.group(2).replace("\\*", "*").rstrip(" .")

    for _number, token in numbers:
        if token not in toc:
            continue
        for line in parsed.splitlines():
            heading = re.match(rf"^### {re.escape(token)}\. (.*)$", line)
            if heading and heading.group(1).rstrip(" .") != toc[token]:
                problems.append(
                    f"section {token}: title '{heading.group(1).strip()}' "
                    f"differs from contents '{toc[token]}'"
                )

    # The contents and the body of this edition number their sections
    # differently. The offset is uniform, so it is reported once.
    if toc and plain:
        offset = plain[0][0] - min(int(key) for key in toc if key.isdigit())
        if offset:
            problems.append(
                f"the table of contents and the body disagree on section numbers: "
                f"the body is offset by {offset} (contents start at "
                f"{min(int(k) for k in toc if k.isdigit())}, body at {plain[0][0]})"
            )

    return problems


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Parse a raw Laws.Africa PDF text dump into structured Markdown."
    )
    parser.add_argument("path", type=Path, help="the raw .md file to parse")
    parser.add_argument(
        "--check",
        action="store_true",
        help="report what would change without writing anything",
    )
    parser.add_argument(
        "--no-backup", action="store_true", help="do not write a .bak copy"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write the result to this path instead of editing in place",
    )
    args = parser.parse_args(argv)

    if not args.path.is_file():
        print(f"error: not a file: {args.path}", file=sys.stderr)
        return 2

    original = args.path.read_text(encoding="utf-8")
    parsed = parse(original)

    if args.check:
        if parsed == original:
            print(f"ok       {args.path} (already formatted)")
        else:
            print(f"would change  {args.path}")
            print(f"  {len(original.splitlines())} lines -> {len(parsed.splitlines())} lines")
    else:
        destination = args.out or args.path
        if args.out is None and not args.no_backup:
            shutil.copy2(args.path, args.path.with_suffix(args.path.suffix + ".bak"))
        destination.write_text(parsed, encoding="utf-8")
        print(f"formatted  {destination}")
        print(f"  {len(original.splitlines())} lines -> {len(parsed.splitlines())} lines")

    problems = validate(original, parsed)
    if problems:
        print(f"\n{len(problems)} issue(s) to review against the source:")
        for problem in problems:
            print(f"  - {problem}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
