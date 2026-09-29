#!/usr/bin/env python3
"""Reformat raw or half-parsed Uganda legislation into the TruthLens house style.

House style (as in ``knowledge/corpus/legislations/penal_code_act.md``):

    # Uganda

    # Penal Code Act

    ## Chapter 120
    - **Commenced on:** 15 June 1950
    - _[This is the version of this document ...]_

    **An Act to establish a code of criminal law.**

    ## Part I - Preliminary

    ### 1. Interpretation

    **(1)** Text of the subsection.
    - **(a)** Text of the lettered item.
      - **(i)** Text of the roman-numeral item.
    **"term"** means something.

Each source arrived in a different shape and gets its own repair pass:

  income_tax_act.md              raw dump lost; body survives in the .bak file
                                 after the leaked table of contents, with ULII
                                 running headers/footers fused into the text.
  companies_act.md               raw ULII scrape: bare ``(1)`` / ``(a)``
                                 markers on their own lines, plain-text
                                 Part and section titles.
  advocates_act.md               lightly parsed ULII scrape: has ``## Part`` /
                                 ``###`` headings but still bare markers and
                                 plain quoted terms.
  1995_constitution_of_uganda.md parsed scan with bolded headings, orphaned
                                 article numbers and ``- (1)`` bullets.
  National_Teachers_Act_2026.md  gazette OCR dump with an arrangement block in
                                 front, duplicated prints and fused markers.

All transforms run in place and are idempotent, so the script is safe to rerun.

Usage
-----
    python scripts/reformat_legislation.py --target all
    python scripts/reformat_legislation.py --target companies_act --check
    python scripts/reformat_legislation.py --target all --no-backup
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGISLATIONS = ROOT / "knowledge" / "corpus" / "legislations"

QUOTE_MAP = {
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u00a0": " ",
    "\ufeff": "",
}

FRONT_NOTES = (
    "- **Commenced on:** 1 July 1997\n"
    "- _[This is the version of this document as it was at 31 December 2000 to 30 June 2001.]_\n"
    "- _[Note: This legislation was revised and consolidated as at 31 December 2000 and "
    "31 December 2023 by the Law Reform Commission of Uganda. All subsequent amendments "
    "have been researched and applied by Laws.Africa for ULII.]_"
)


def normalize_quotes(text: str) -> str:
    for bad, good in QUOTE_MAP.items():
        text = text.replace(bad, good)
    return re.sub(r"\u00ab\s*|\s*\u00bb", '"', text)


MARKER_RE = re.compile(
    r"^\((?P<m>\d+[A-Z]?|[a-z]{1,3}|[ivxlcdm]{1,6}|[A-Z])\)\s*(?P<t>.*)$"
)
SECTION_HEAD_RE = re.compile(r"^(\d+[A-Z]?)\.\s+(\S.*)$")
CHAPTER_RE = re.compile(r"^Chapter\s+(\d+)\s*$")
SCHEDULE_RE = re.compile(r"^Schedule\s+(\d+)\s*(?:\(.*\))?\s*$", re.IGNORECASE)
REPEALED_RE = re.compile(r"^\[.*\]$")
DOTTED_RE = re.compile(r"\.{4,}")

TERM_VERBS = (
    "means", "includes", "include", "has", "is", "refers",
    "denotes", "implies", "consists", "applies",
)
_VERB_ALT = "|".join(TERM_VERBS)
TERM_RE = re.compile(
    r'^(?P<term>"[^"]{1,160}"(?:\s+(?:or|and)\s+"[^"]{1,160}")*)\s*,?\s+'
    rf"(?P<rest>[^;.\n]{{0,90}}?\b(?:{_VERB_ALT})\b.*)$"
)
BARE_TERM_RE = re.compile(
    r'^(?P<term>"[^"]{1,160}"(?:\s+(?:or|and)\s+"[^"]{1,160}")*)\s*,?\s+'
    r"(?P<rest>\S.*)$"
)


def marker_kind(marker: str) -> str:
    if marker[0].isdigit():
        return "num"
    if marker.isupper():
        return "upper"
    if re.fullmatch(r"[ivxlcdm]+", marker.lower()):
        return "roman"
    return "alpha"


def tidy(lines: list[str]) -> list[str]:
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
    return out


def bold_definition(line: str) -> str | None:
    """Bold a leading ``"term"`` + defining verb, else return None."""
    match = TERM_RE.match(line)
    if match:
        return f"**{match.group('term')}** {match.group('rest')}"
    match = BARE_TERM_RE.match(line)
    if match and re.search(r"\b(?:means|includes|include|has|is|refers)\b", match.group("rest")):
        return f"**{match.group('term')}** {match.group('rest')}"
    return None


# ---------------------------------------------------------------------------
# Bare-marker body converter (companies_act, advocates_act)
# ---------------------------------------------------------------------------


def convert_bare_markers(lines: list[str]) -> list[str]:
    """Rewrite bare ``(1)`` / ``(a)`` marker lines into rich Markdown.

    ``(1)``  numeric subsection -> ``**(1)** text``
    ``(a)``  lettered item      -> ``- **(a)** text``
    ``(i)``  roman item         -> ``  - **(i)** text`` nested under (a)
    ``(A)``  upper item         -> ``  - **(A)** text`` nested under (i)

    A marker may sit on its own line with the text on the following line(s),
    or inline with its text. Plain text attaches to the last marker opened; a
    leading ``"term"`` + defining verb becomes its own bolded definition.
    """
    tokens: list[tuple[str, str]] = []
    for raw in lines:
        line = normalize_quotes(raw).strip()
        if not line:
            continue
        match = MARKER_RE.match(line)
        if match:
            marker = match.group("m")
            rest = match.group("t").strip()
            tokens.append(("m", f"{marker} {rest}" if rest else marker))
        elif SECTION_HEAD_RE.match(line) or line.startswith(("#", "**An Act")):
            tokens.append(("s", line))
        else:
            tokens.append(("t", line))

    out: list[str] = []
    stack: list[str] = []
    pending: tuple[str, str] | None = None  # (marker, text-so-far)
    last_structure = False

    def flush_pending() -> None:  # noqa: F811
        nonlocal pending, last_structure
        if pending is None:
            return
        marker, text = pending
        pending = None
        last_structure = False
        kind = marker_kind(marker)
        if kind == "num":
            render_blank(out)
            out.append(f"**({marker})** {text}".rstrip())
            stack.clear()
            return
        if kind == "alpha":
            while stack and stack[-1] != "num":
                stack.pop()
        else:
            while stack and stack[-1] in ("roman", "upper"):
                stack.pop()
            while stack and stack[-1] not in ("alpha", "num"):
                stack.pop()
        nested = bool(stack) and stack[-1] in ("alpha", "upper")
        indent = "  " if nested else ""
        stack.append(kind)
        if not nested and out and out[-1] and not out[-1].startswith(("- ", "**(")):
            out.append("")
        out.append(f"{indent}- **({marker})** {text}".rstrip())

    for kind, value in tokens:
        if kind == "s":
            flush_pending()
            stack.clear()
            render_blank(out)
            out.append(value)
            last_structure = True
            continue
        if kind == "m":
            flush_pending()
            marker, _, text = value.partition(" ")
            pending = (marker, text.strip())
            last_structure = False
            continue
        # plain text
        if pending is not None:
            marker, text = pending
            definition = bold_definition(value)
            if definition is not None:
                flush_pending()
                render_blank(out)
                out.append(definition)
                render_blank(out)
            elif text:
                pending = (marker, f"{text} {value}")
            else:
                pending = (marker, value)
            last_structure = False
        else:
            definition = bold_definition(value)
            if definition is not None:
                render_blank(out)
                out.append(definition)
                render_blank(out)
            elif last_structure:
                render_blank(out)
                out.append(value)
            elif out and out[-1]:
                out[-1] = f"{out[-1]} {value}"
            else:
                out.append(value)
            last_structure = False
    flush_pending()
    return tidy(out)


def render_blank(out: list[str]) -> None:
    if out and out[-1] != "":
        out.append("")


# ---------------------------------------------------------------------------
# Income Tax Act: repair the salvaged body (.bak)
# ---------------------------------------------------------------------------

ULII_RUNNING_RE = re.compile(
    r"\s*By\s+Ulii\.org\s+and\s+Laws\.Africa\.\s+Share\s+widely\s+and\s+freely\.\s*\d*\s*"
    r"(?:Income\s+Tax\s+Act\s+\(Chapter\s+338\)\s+Uganda\s*)?"
)
TAX_HEADER_INLINE_RE = re.compile(r"\s+Income Tax Act \(Chapter 338\)\s+Uganda\s*")


def repair_income_tax(raw: str) -> str:
    """Rebuild income_tax_act.md from its salvaged body in the .bak file."""
    bak = LEGISLATIONS / "income_tax_act.md.bak"
    if not bak.exists():
        raise ValueError(f"salvaged body not found: {bak}")

    lines = normalize_quotes(bak.read_text(encoding="utf-8")).splitlines()

    # The real front matter and table of contents were mangled in the first
    # parse; the body proper begins at the last clean "Part I - Preliminary".
    start = None
    for index, line in enumerate(lines):
        if line.strip() == "Part I \u2013 Preliminary" and not DOTTED_RE.search(line):
            start = index
    if start is None:
        raise ValueError("could not locate the body start in the .bak file")

    body: list[str] = []
    for line in lines[start:]:
        if DOTTED_RE.search(line):
            continue
        stripped = line.strip()
        if not stripped:
            continue
        stripped = ULII_RUNNING_RE.sub("  ", stripped).strip()
        stripped = TAX_HEADER_INLINE_RE.sub(" ", stripped).strip()
        if stripped:
            body.append(stripped)

    # Split any lines where a "Schedule N (s. ...)" or "Part X \u2013 Title" heading was fused.
    SCHEDULE_HEAD_RE = re.compile(
        r"^(?P<ord>First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth)\s+Schedule\s+\((?P<xref>s{1,2}\.\s*[\d,\s()]+)\)\s*(?P<rest>.*)$"
    )
    pieces: list[str] = []
    for line in body:
        chunks = re.split(r"\s+(?=\b(?:First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth)\s+Schedule\s+\(s{1,2}\.)", line)
        for chunk in chunks:
            pieces.extend(
                part.strip()
                for part in re.split(r"\s+(?=Part\s+[IVXL]+\s+[\u2013\u2014-])", chunk)
                if part.strip()
            )

    # Fold a bare "Part VI" (page-break continuation) onto the section heading above.
    folded: list[str] = []
    skip_next = False
    for i, piece in enumerate(pieces):
        if skip_next:
            skip_next = False
            continue
        m = re.match(r"^### (\d+[A-Z]?)\.(.*)$", piece)
        if m and i + 1 < len(pieces) and re.fullmatch(r"Part\s+[IVXL]+\s*", pieces[i + 1]):
            folded.append(f"### {m.group(1)}. {m.group(2).strip()} {pieces[i + 1].strip()}")
            skip_next = True
            continue
        folded.append(piece)

    output: list[str] = []
    in_schedule = False
    for line in folded:
        if line == "Part I \u2013 Preliminary":
            render_blank(output)
            output.append("## Part I \u2013 Preliminary")
            render_blank(output)
            continue
        schedule_head = SCHEDULE_HEAD_RE.match(line)
        if schedule_head:
            render_blank(output)
            output.append(f"## {schedule_head.group('ord')} Schedule ({schedule_head.group('xref')})")
            render_blank(output)
            in_schedule = True
            if schedule_head.group("rest"):
                output.append(schedule_head.group("rest").strip().rstrip("."))
                render_blank(output)
            continue
        part = re.match(r"^Part\s+([IVXL]+)\s*[\u2013\u2014-]\s*(.*)$", line)
        if part and part.group(2) and not MARKER_RE.match(part.group(2)):
            render_blank(output)
            title = part.group(2).strip().rstrip(".")
            output.append(f"**Part {part.group(1)} \u2013 {title}**" if in_schedule else f"## Part {part.group(1)} \u2013 {title}")
            render_blank(output)
            continue
        heading = re.match(r"^### (\d+[A-Z]?)\.\s*(.*)$", line)
        if heading:
            render_blank(output)
            output.append(f"### {heading.group(1)}. {heading.group(2).strip().rstrip('.')}")
            render_blank(output)
            continue
        marker = MARKER_RE.match(line)
        if marker and marker.group("t"):
            number = marker.group("m")
            rest = marker.group("t")
            definition = bold_definition(rest)
            if definition is not None:
                definition = f"**({number})** {definition}"
            if marker_kind(number) == "num":
                if not output or (output and output[-1] != ""):
                    render_blank(output)
                output.append(f"**({number})** {rest}")
            else:
                output.append(f"- **({number})** {rest}")
            continue
        if re.match(r"^(?:\*\*\(|\- \*\*\()", line):
            if output and output[-1]:
                render_blank(output)
            output.append(line)
            continue
        definition = bold_definition(line)
        if definition is not None:
            render_blank(output)
            output.append(definition)
            render_blank(output)
            continue
        if output and output[-1] and not line.startswith(("### ", "## ", "Part ")):
            output[-1] = f"{output[-1]} {line}"
        else:
            render_blank(output)
            output.append(line)

    front = (
        "# Uganda\n\n"
        "# Income Tax Act\n\n"
        "## Chapter 338\n"
        f"{FRONT_NOTES}\n\n"
    )
    return front + "\n".join(tidy(output))


# ---------------------------------------------------------------------------
# Companies Act / Advocates Act front matter
# ---------------------------------------------------------------------------


def _companies_front(raw_lines: list[str]) -> tuple[list[str], int]:
    """Turn the raw ULII front matter into house style, return body start."""
    out: list[str] = []
    index = 0
    seen_act = False
    for index, line in enumerate(raw_lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped == "Uganda":
            out.append("# Uganda")
            out.append("")
        elif stripped == "Companies Act":
            out.append("# Companies Act")
            out.append("")
            seen_act = True
        elif CHAPTER_RE.match(stripped):
            out.append(f"## {stripped}")
            out.append("")
        elif REPEALED_RE.match(stripped):
            out.append(f"- _{stripped}_")
        elif re.match(r"^Published in Uganda Gazette", stripped):
            out.append(f"- Published in {stripped[len('Published in '):]}")
        elif re.match(r"^(Assented to on|Commenced on)", stripped):
            verb, _, rest = stripped.partition(" on ")
            out.append(f"- **{verb} on:** {rest}")
        elif re.match(r"^(An Act|AN ACT)\b", stripped):
            out.append(f"**{stripped}**")
            out.append("")
            index += 1
            break
        elif seen_act and not DOTTED_RE.search(stripped):
            # The long title runs to the "An Act ..." line; keep scanning.
            continue
        else:
            out.append(stripped)
    return out, index


def transform_companies(raw: str) -> str:
    lines = normalize_quotes(raw).splitlines()
    front, start = _companies_front(lines)

    body: list[str] = []
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped:
            continue
        if DOTTED_RE.search(stripped):
            continue
        part = re.match(r"^Part\s+([IVXL]+)\s*[\u2013\u2014-]\s*(.*)$", stripped)
        if part and part.group(2):
            body.append(f"## Part {part.group(1)} \u2013 {part.group(2).strip()}")
            continue
        if re.match(r"^Schedule\s+(\d+|One|Two|Three)\b", stripped, re.I):
            body.append(f"## {stripped}")
            continue
        if re.match(r"^Table\s+[A-F]\s*$", stripped, re.I):
            body.append(f"#### {stripped}")
            continue
        heading = SECTION_HEAD_RE.match(stripped)
        if heading and not MARKER_RE.match(stripped):
            title = heading.group(2)
            inner = MARKER_RE.match(title)
            if inner:
                body.append(f"### {heading.group(1)}.")
                body.append(title)
            else:
                body.append(f"### {heading.group(1)}. {title}")
            continue
        body.append(stripped)

    rendered = convert_bare_markers(body)
    return "\n".join(tidy(front + rendered)) + "\n"


def transform_advocates(raw: str) -> str:
    lines = normalize_quotes(raw).splitlines()
    front: list[str] = []
    body_start = 0
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped == "# Uganda":
            front.extend(["# Uganda", ""])
        elif stripped == "# Advocates Act":
            front.extend(["# Advocates Act", ""])
        elif re.match(r"^## Chapter\s+\d+$", stripped):
            front.append(stripped)
            front.append("")
        elif re.match(r"^Commenced on\s+", stripped):
            front.append(f"- **Commenced on:** {stripped[len('Commenced on'):].strip()}")
        elif stripped.startswith("> ["):
            front.append(f"- _{stripped[2:].strip().strip('[]')}_")
        elif re.match(r"^(An Act|AN ACT)\b", stripped):
            front.append(f"**{stripped}**")
            front.append("")
            body_start = index + 1
            break
        else:
            front.append(stripped)

    body = convert_bare_markers(line.strip() for line in lines[body_start:])
    return "\n".join(tidy(front + body)) + "\n"


# ---------------------------------------------------------------------------
# 1995 Constitution of Uganda
# ---------------------------------------------------------------------------

CONST_BOILER_RE = re.compile(r"^## \*\*National objectives and directive")


def unbold(text: str) -> str:
    return text.replace("**", "")


def _normalize_constitution_markers(raw: str) -> str:
    """Bold bare letter/roman clause markers on an already house-styled Constitution."""
    out: list[str] = []
    for line in normalize_quotes(raw).splitlines():
        stripped = line.rstrip()
        s = stripped.strip()
        if not s:
            if out and out[-1] != "":
                out.append("")
            continue
        # Normalise ``#### IX. **Title**`` objective headings to ``- IX. **Title**``
        obj = re.match(r"^#{1,4}\s+([IVXLC]+)\.\s+\*\*(.+?)\*\*\s*$", s)
        if obj:
            out.append(f"- {obj.group(1)}. **{obj.group(2)}**")
            continue
        clause = re.match(
            r"^(\s*)- \((\d+[A-Za-z]?|[a-z]{1,3}|[ivxlcdm]{1,6})\)\s+(.*)$",
            stripped,
        )
        if clause and "**(" not in stripped:
            indent, marker, text = clause.group(1), clause.group(2), clause.group(3)
            kind = marker_kind(marker)
            nest = "  " if kind in ("roman", "upper") and not indent else indent
            out.append(f"{nest}- **({marker})** {text}")
            continue
        out.append(stripped)
    return "\n".join(tidy(out)) + "\n"


def transform_constitution(raw: str) -> str:
    lines = normalize_quotes(raw).splitlines()

    # Already converted to house style: only normalise bare clause markers.
    if lines and lines[0].strip() == "# Uganda" and any(
        re.match(r"^##\s+(National objectives|Chapter)\b", line.strip()) for line in lines[:40]
    ):
        return _normalize_constitution_markers(raw)

    # Drop the ULII download-boilerplate block and duplicate cover titles.
    start = 0
    for index, line in enumerate(lines):
        if CONST_BOILER_RE.match(line.strip()):
            start = index
            break
    else:
        raise ValueError("could not find the constitution body start")

    outline = ["# Uganda", "", "# Constitution of the Republic of Uganda", ""]

    body = lines[start:]
    out: list[str] = []
    orphan_number: str | None = None

    for line in body:
        stripped = line.rstrip()
        s = stripped.strip()
        if not s:
            continue
        if re.match(r"^By Ulii\.org and Laws\.Africa", s) or re.fullmatch(
            r"(Constitution of the Republic of Uganda|Uganda|\d{1,3})", s
        ):
            continue
        head = re.match(r"^(#{1,4}) \*\*(.+?)\*\*\s*$", stripped)
        if head:
            text = unbold(head.group(2))
            text = re.sub(r"^Chapter\s+(\w+)\s+(.+)$", r"Chapter \1 \u2013 \2".replace("\\u2013", "\u2013"), text)
            if orphan_number:
                text = f"{orphan_number}. {text}"
                orphan_number = None
            out.append(f"{head.group(1)} {text}")
            continue
        orphan = re.match(r"^\*\*(\d+[A-Z]?)\*\*\s*$", stripped)
        if orphan:
            orphan_number = orphan.group(1)
            continue
        clause = re.match(r"^- \((\d+[A-Za-z]?|[a-z]{1,2}|[ivxlcdm]{1,6})\)\s+(.*)$", stripped)
        if clause and not DOTTED_RE.search(stripped):
            marker, text = clause.group(1), clause.group(2)
            kind = marker_kind(marker)
            if orphan_number:
                out.append(f"### {orphan_number}. {unbold(text)}")
                orphan_number = None
            elif kind == "num":
                out.append(f"**({marker})** {text}")
            else:
                indent = "  " if kind in ("roman", "upper") else ""
                out.append(f"{indent}- **({marker})** {text}")
            continue
        if not stripped.startswith(("#", "- (", "**")):
            definition = bold_definition(stripped)
            if definition is not None:
                out.append(definition)
                continue
        out.append(stripped)

    return "\n".join(tidy(outline + out)) + "\n"


PDF_FRONT = {
    "patents_act": (
        "# Uganda\n\n# Patents Act\n\n## Chapter 216\n\n"
        "- **Commenced on:** 15 October 1993\n"
        "> **Repealed**\n"
        "- _This is the version of this document as it was at 31 December 2000 to 4 April 2002._\n"
        "- _Note: The version of the Act as at 31 December 2000 was revised and consolidated by the "
        "Law Reform Commission of Uganda. All subsequent amendments have been researched and applied "
        "by Laws.Africa for ULII._\n"
        "- _Repealed by Industrial Property Act, 2014 (Act 3 of 2014) on 1 April 2015_\n\n"
        "**An Act to provide for the grant, registration and protection of patents and for other "
        "purposes incidental thereto.**\n\n"
    ),
    "civil_procedure_act": (
        "# Uganda\n\n# Civil Procedure Act\n\n## Chapter 282\n\n"
        "- **Commenced on:** 1 January 1929\n"
        "- _This is the version of this document at 31 December 2023._\n"
        "- _[Note: This legislation was revised and consolidated as at 31 December 2000 and "
        "31 December 2023 by the Law Reform Commission of Uganda. All subsequent amendments have "
        "been researched and applied by Laws.Africa for ULII.]_\n\n"
        "**An Act to make provision for procedure in civil courts.**\n\n"
    ),
}

_LA_NORMALIZE = {
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
}


def transform_laws_africa_pdf(raw: str, name: str) -> str:
    """Rebuild the Patents Act / Civil Procedure Act from the Laws.Africa
    consolidated PDF dump (``sources/lawsafrica/*.txt``). Extracts the body
    starting at the first dot-free ``Part I`` heading, discards the table of
    contents (dotted leaders) and the page-header/footer noise, feeds the bare
    ``(N)`` / ``(a)`` markers through the shared body converter and prepends the
    canonical front matter."""
    for bad, good in _LA_NORMALIZE.items():
        raw = raw.replace(bad, good)
    raw = normalize_quotes(raw)
    lines = raw.splitlines()

    body_start = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or DOTTED_RE.search(stripped):
            continue
        if re.match(r"^Part\s+I\s*[\u2013\u2014-]\s*\S", stripped):
            body_start = index
            break
    if body_start is None:
        raise ValueError(f"could not locate the 'Part I' body start in the {name} source")

    expanded: list[str] = []
    for line in lines[body_start:]:
        stripped = line.strip()
        if not stripped:
            continue
        if DOTTED_RE.search(stripped):
            continue
        if re.match(r"^By\s+Laws\.Africa\b", stripped):
            continue
        if re.match(r"^(?:Patents Act \(Chapter 216\)|Civil Procedure Act \(Chapter 282\))\s+Uganda$", stripped):
            continue
        if re.match(r"^Repealed$", stripped) or stripped == "Uganda":
            continue
        if re.fullmatch(r"\d+", stripped):
            continue
        if re.match(r"^(Part|Schedule)\b", stripped):
            expanded.append(reword_part_title(stripped))
            continue
        if re.match(r"^\(\d+[A-Z]?\)\s*$", stripped):
            continue
        match = SECTION_HEAD_RE.match(stripped)
        if match:
            expanded.append(f"### {match.group(1)}. {match.group(2)}")
            continue
        expanded.append(stripped)

    body = convert_bare_markers(expanded)
    front = PDF_FRONT[name].splitlines()
    return "\n".join(tidy([*front, "", *body])) + "\n"


def transform_ulii_house(raw: str) -> str:
    """Formats whose body already matches the rich style (``## Part`` / ``### N.`` /
    ``**(N)**`` / bold definitions) but whose front matter and ``- (a)`` dash
    bullets use the older ULII conventions. Used for patents/civil procedure."""
    lines = raw.splitlines()

    front: list[str] = []
    body_start = 0
    in_front = True
    toc = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not in_front:
            break
        if not stripped:
            continue
        if toc:
            if re.match(r"^##\s*Part\b", stripped) or re.match(r"^(-{3,}|_{3,}|>+)\s*$", stripped):
                toc = False
            else:
                continue
        if re.match(r"^(?:_+|\*\*)?An Act\b", stripped):
            front.append(f"**{stripped.strip('_').strip('*')}**")
            front.append("")
            continue
        if re.match(r"^##\s*Part\b", stripped):
            body_start = index
            in_front = False
            continue
        if re.match(r"^# (.+)$", stripped):
            title = re.match(r"^# (.+)$", stripped).group(1)
            if title != "Uganda":
                front.extend(["# Uganda", "", f"# {title}", ""])
            continue
        if re.match(r"^\*\*Uganda: Chapter\s+(\d+)\*\*$", stripped):
            chapter = re.match(r"^\*\*Uganda: Chapter\s+(\d+)\*\*$", stripped).group(1)
            front.append(f"## Chapter {chapter}")
            front.append("")
            continue
        if re.match(r"^## Chapter \d+$", stripped):
            front.append(stripped)
            front.append("")
            continue
        if re.match(r"^\*\*Commenced on\s+", stripped):
            front.append(f"- **Commenced on:** {stripped[len('**Commenced on '):].rstrip('*').strip()}")
            continue
        if stripped.startswith("> "):
            content = stripped[2:].strip()
            if not content:
                continue
            if content.strip("*") == "Repealed":
                front.append("**Repealed**")
            elif content.startswith("["):
                front.append(f"- _{content.strip('[]')}_")
            else:
                front.append(stripped)
            continue
        if re.match(r"^>+\s*$", stripped) or re.match(r"^(-{3,}|_{3,})\s*$", stripped):
            continue
        if stripped == "## Contents":
            toc = True
            continue
        front.append(stripped)

    body_run: list[str] = []
    skip_toc = False
    for line in lines[body_start:]:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped == "## Contents":
            skip_toc = True
            continue
        if skip_toc:
            if re.match(r"^(-{3,}|_{3,}|>+)\s*$", stripped) or re.match(r"^## Part\b", stripped):
                skip_toc = False
            else:
                continue
        if re.match(r"^(-{3,}|_{3,}|>+)\s*$", stripped):
            continue
        m = re.match(r"^- \(([a-z0-9]+)\)\s+(.*)$", stripped)
        if m:
            body_run.append(f"- **({m.group(1)})** {m.group(2)}")
        else:
            body_run.append(stripped)

    return "\n".join(tidy(front + body_run)) + "\n"


# ---------------------------------------------------------------------------
# National Teachers Act 2026 (gazette OCR dump)
# ---------------------------------------------------------------------------

OCR_FIXES = {
    "(c\\": "(c)",
    "(b\\": "(b)",
    " funcf": " functions",
    "assj": "assign",
    "conti professional development": "continuous professional development",
    " pmposes ": " purposes ",
    "ed\u201eP rprogrammes": "educational programmes",
    "deg^": "degree",
    "turpitude 1 by a court": "turpitude by a court",
    " A , n National Teachers ActAct 11 202g": "",
    "Inst,rations Act": "Institutions Act",
    " Comnci.1s": " Council",
    " rime ": " time ",
    " By Ulii.org and Laws.Africa. Share widely and freely.": "",
    '. institution" means a school which is founded "PUblby': '"public education institution" means a school which is founded by',
    ' "Linthe District Service Commission': ' in the District Service Commission',
    ' "serV1thea\u00b0ninPthe education service': ' in the education service',
    ' t \u201e means salary': ' "statutory grant" means salary',
    ' "statutory gran': ' "statutory grant"',
    ' "PG""^ided': ' provided to',
    " SCh00'S a\u2018 \u2019 'a,e bY": ' schools and paid by',
    ' "teacher "means': ' "teacher" means',
    ' "statutory grant"t" means salary': ' "statutory grant" means salary',
    ' "statutory grant" instructional material grants given provided to': ' instructional material grants provided to',
    " SCh00'S a' ' 'a,e bY Government": ' schools and paid by Government',
    r'- -a. \*• means a tertiary institution, other degree': '"tertiary institution" means a tertiary institution other than',
    ' "university as defined': ' a university as defined',
    ' \u201cmeans salary': ' "statutory grant" means salary',
}

FUSED_MARKER_RE = re.compile(
    r";\s+(?:(?:and|or)\s+)?(?=\([a-z]{1,2}\\\s|\([a-z]{1,2}\)\s|[0-9]+\)\s)"
)


def _split_fused_markers(line: str) -> list[str]:
    parts: list[str] = []
    cursor = 0
    for match in FUSED_MARKER_RE.finditer(line):
        parts.append(line[cursor : match.start()])
        cursor = match.end()
    parts.append(line[cursor:])
    return [part for part in parts if part.strip()]


def transform_teachers(raw: str) -> str:
    lines = normalize_quotes(raw).splitlines()

    # The arrangement of sections is reprinted in front; the body begins at
    # the last "## Part I-Preliminary" heading.
    start = None
    for index, line in enumerate(lines):
        if re.match(r"^##\s*part\s*i\s*[\u2013\u2014-]\s*preliminary\s*$", line, re.I):
            start = index
    if start is None:
        raise ValueError("could not find the National Teachers body start")

    # Pre-clean every line: apply OCR fixes, then split any "## Part ..."
    # heading that was fused onto the end of a paragraph.
    units: list[str] = []
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped:
            continue
        for bad, good in OCR_FIXES.items():
            stripped = stripped.replace(bad, good)
        for unit in re.split(r"\s+(?=##\s*(?:Part|Schedule)\b)", stripped):
            unit = unit.strip()
            if unit:
                units.append(unit)

    out: list[str] = []

    def emit(piece: str) -> None:
        piece = piece.strip()
        if not piece:
            return
        part = re.match(r"^(Part|Schedule)\s+", piece)
        if re.match(r"^##\s*[Pp]art\b", piece) or re.match(r"^##\s*[Ss]chedule\b", piece):
            outer = re.sub(r"^##\s*", "", piece)
            outer = re.sub(r"\s*[\u2013\u2014-]\s*", " \u2013 ", outer)
            outer = re.sub(r"^part", "Part", outer, count=1, flags=re.I)
            outer = re.sub(r"^schedule", "Schedule", outer, count=1, flags=re.I)
            outer = re.sub(r"\bill\b", "III", outer, flags=re.I)
            outer = re.sub(r"\bii\b(?![a-z])", "II", outer, flags=re.I)
            outer = re.sub(r"\bvi\b(?![a-z])", "VI", outer, flags=re.I)
            outer = re.sub(r"\bix\b(?![a-z])", "IX", outer, flags=re.I)
            outer = re.sub(r"\bI\b(?=\s*\u2013)", "I", outer)
            outer = reword_part_title(outer)
            if out and out[-1]:
                out.append("")
            out.append(outer)
            out.append("")
            return
        if piece.startswith("### "):
            out.append(piece.rstrip())
            out.append("")
            return

        head = MARKER_RE.match(piece)
        if head and head.group("t"):
            marker = head.group("m")
            text = head.group("t")
            kind = marker_kind(marker)
            if kind == "num":
                render_blank(out)
                out.append(f"**({marker})** {text}")
            else:
                indent = "  " if kind in ("roman", "upper") else ""
                out.append(f"{indent}- **({marker})** {text}")
            return

        if piece.count('"') >= 2:
            segs = re.split(
                r";\s+(?=(?:[A-Za-z]|\")[^;\"]{0,40}\"\s+(?:means|includes|has|is|refers)\b)",
                piece,
            )
            if len(segs) > 1:
                for seg in segs:
                    emit(seg)
                return

        definition = bold_definition(piece)
        if definition is not None:
            render_blank(out)
            out.append(definition)
            render_blank(out)
            return
        reconstructed = re.match(
            r"^([A-Za-z][^;\"]{0,40})\"\s+(means|includes|has|is|refers)\b(.*)$",
            piece,
        )
        if reconstructed and piece.count('"') <= 2:
            render_blank(out)
            out.append(f"**\"{reconstructed.group(1)}\"** {reconstructed.group(2)} {reconstructed.group(3).strip()}")
            render_blank(out)
            return
        if out and out[-1] and not out[-1].startswith(("#", "-", "**")):
            out[-1] = f"{out[-1]} {piece}"
        else:
            render_blank(out)
            out.append(piece)

    for unit in units:
        marker = MARKER_RE.match(unit)
        if marker and marker.group("t"):
            for piece in _split_fused_markers(f"({marker.group('m')}) {marker.group('t')}"):
                emit(piece)
        else:
            for piece in _split_fused_markers(unit):
                emit(piece)

    return "\n".join(tidy(out)) + "\n"


def reword(text: str) -> str:
    """Fix known OCR typos inside a section title."""
    return (
        text.replace("Duplication of Part V", "Disapplication of Part V")
        .replace("Registrat,on 0 t0 be a teacher", "Registration of teachers")
    )


def reword_part_title(text: str) -> str:
    """Clean a ``## Part ...`` heading into house title-case form."""
    match = re.match(r"^(Part|Schedule)\s+(.*)$", text)
    if not match:
        return text
    kind, rest = match.group(1), match.group(2)
    body = re.split(r"\s*[\u2013\u2014]\s*", rest)
    if len(body) == 2:
        title = " \u2013 ".join(part.strip() for part in body)
    else:
        title = rest.strip()
    if kind == "Part":
        return f"## Part {title}"
    return f"## Schedule {title}"


# ---------------------------------------------------------------------------
# Data Protection Act (presidential assent dump + Arrangement TOC)
# ---------------------------------------------------------------------------

DATA_PROTECTION_FRONT = """\
# Uganda

# Data Protection and Privacy Act

## Act 9 of 2019

- **Assented to on:** 25 February 2019
- **Commenced on:** *(not stated in the source)*

**An Act to protect the privacy of the individual and of personal data by regulating the collection and processing of personal information; to provide for the rights of the persons whose data is collected and the obligations of data collectors, data processors and data controllers; to regulate the use or disclosure of personal information; and for related matters.**
"""


def transform_data_protection(raw: str) -> str:
    """Strip Arrangement of Sections TOC and normalise markers to house style."""
    raw = normalize_quotes(raw)
    lines = raw.splitlines()

    body_start = None
    for index, line in enumerate(lines):
        if re.match(r"^##\s*Part\s+I\b", line.strip()):
            # Prefer the body Part I after any Arrangement block.
            body_start = index
    if body_start is None:
        raise ValueError("could not locate Part I body start in data_protection_act")

    body: list[str] = []
    for line in lines[body_start:]:
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^(-{3,}|_{3,})\s*$", stripped):
            continue
        if stripped in ("## Arrangement of Sections", "## Contents"):
            continue
        m = re.match(r"^- \(([a-z0-9]+)\)\s+(.*)$", stripped)
        if m:
            body.append(f"- **({m.group(1)})** {m.group(2)}")
            continue
        body.append(stripped)

    front = DATA_PROTECTION_FRONT.splitlines()
    return "\n".join(tidy([*front, "", *body])) + "\n"


# ---------------------------------------------------------------------------
# Bank of Uganda / Acts of Parliament (ULII rich scrape with bare 1. / a.)
# ---------------------------------------------------------------------------

ULII_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(https?://[^)]+\)")
BARE_NUM_SUBSEC_RE = re.compile(r"^(\d+)\.\s+(.*)$")
BARE_LETTER_RE = re.compile(r"^([a-z])\.\s+(.*)$", re.I)
TEACHERS_FRONT = """\
# Uganda

# National Teachers Act, 2026

## Act 11 of 2026

- **Published in:** Uganda Gazette
- _Note: Gazette OCR dump cleaned into TruthLens house style. Section numbering may require verification against the official Act._

**An Act to provide for the regulation of the teaching profession; to establish the National Teachers Council; and for related matters.**
"""


def strip_ulii_md_links(text: str) -> str:
    """Replace ``[label](ulii-url)`` with just ``label``."""
    return ULII_MD_LINK_RE.sub(r"\1", text)


def transform_ulii_numbered(raw: str) -> str:
    """Normalise Bank of Uganda / Acts of Parliament style scrapes.

    Converts bare ``1.`` / ``a.`` markers under sections into ``**(1)**`` /
    ``- **(a)**``, strips ULII inline anchor links, and flattens blockquote
    notes into house-style italic bullets.
    """
    raw = normalize_quotes(strip_ulii_md_links(raw))
    lines = raw.splitlines()
    out: list[str] = []
    in_amendments = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            if out and out[-1] != "":
                out.append("")
            continue
        if re.match(r"^(-{3,}|_{3,})\s*$", stripped):
            continue

        if stripped == "### Amendments":
            in_amendments = True
            continue

        if re.match(r"^##\s+", stripped):
            in_amendments = False

        if stripped.startswith("> "):
            content = stripped[2:].strip()
            if not content:
                continue
            if content.startswith("**Note:**"):
                note = content.replace("**Note:**", "Note:", 1).strip()
                out.append(f"- _{note}_")
            elif content.startswith("**Long Title:**"):
                title = content.replace("**Long Title:**", "", 1).strip()
                if not title.startswith("**"):
                    title = f"**{title}**"
                render_blank(out)
                out.append(title)
                out.append("")
            else:
                out.append(f"- _{content.strip('*')}_")
            continue

        # Unnumbered sub-part labels under a Part (e.g. "### Bank of Uganda")
        if (
            stripped.startswith("### ")
            and not re.match(r"^###\s+\d+[A-Z]?\.", stripped)
            and not in_amendments
        ):
            label = stripped[4:].strip()
            render_blank(out)
            out.append(f"#### {label}")
            out.append("")
            continue

        if in_amendments and BARE_NUM_SUBSEC_RE.match(stripped):
            rest = BARE_NUM_SUBSEC_RE.match(stripped).group(2)
            out.append(f"- {rest}")
            continue

        letter = BARE_LETTER_RE.match(stripped)
        if letter and not stripped.startswith("#"):
            marker = letter.group(1).lower()
            text = letter.group(2)
            out.append(f"- **({marker})** {text}")
            continue

        num = BARE_NUM_SUBSEC_RE.match(stripped)
        if num and not stripped.startswith("#") and not re.match(r"^###\s+", stripped):
            # Avoid converting "### N. Title" (already handled) or front lists
            # that are amendment notes (handled above). Section subsections:
            marker = num.group(1)
            text = num.group(2)
            # Skip if this looks like a top-level front amendment still
            if text.startswith("_Amended by_") or text.startswith("Amended by"):
                out.append(f"- {text}")
                continue
            render_blank(out)
            out.append(f"**({marker})** {text}")
            continue

        # Definitions already as ``- **"term"** means``
        m = re.match(r"^- \(([a-z0-9]+)\)\s+(.*)$", stripped)
        if m:
            out.append(f"- **({m.group(1)})** {m.group(2)}")
            continue

        out.append(stripped)

    return "\n".join(tidy(out)) + "\n"


def transform_teachers_with_front(raw: str) -> str:
    """Run the Teachers OCR transform and ensure house-style front matter."""
    body = transform_teachers(raw)
    if body.lstrip().startswith("# Uganda"):
        return body
    front = TEACHERS_FRONT.splitlines()
    return "\n".join(tidy([*front, "", *body.splitlines()])) + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

TARGETS: dict[str, tuple[Path, object]] = {
    "income_tax_act": (LEGISLATIONS / "income_tax_act.md", repair_income_tax),
    "companies_act": (LEGISLATIONS / "companies_act.md", transform_companies),
    "advocates_act": (LEGISLATIONS / "advocates_act.md", transform_advocates),
    "constitution": (
        LEGISLATIONS / "1995_constitution_of_uganda.md",
        transform_constitution,
    ),
    "national_teachers": (
        LEGISLATIONS / "National_Teachers_Act_2026.md",
        transform_teachers_with_front,
    ),
    "patents_act": (LEGISLATIONS / "patents_act.md", transform_ulii_house),
    "civil_procedure_act": (
        LEGISLATIONS / "civil_procedure_act.md",
        transform_ulii_house,
    ),
    "data_protection_act": (
        LEGISLATIONS / "data_protection_act.md",
        transform_data_protection,
    ),
    "bank_of_uganda_act": (
        LEGISLATIONS / "bank_of_uganda_act.md",
        transform_ulii_numbered,
    ),
    "acts_of_parliament": (
        LEGISLATIONS / "acts_of_parliament.md",
        transform_ulii_numbered,
    ),
}


def _already_done(path: Path) -> bool:
    """Heuristic: a converted file starts with ``# Uganda``, has a ``## `` heading
    and no bare marker bullets still left to convert."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "# Uganda":
        return False
    if "## " not in text:
        return False
    for line in lines:
        if re.match(r"^- \([a-z0-9]+\)", line) or re.match(r"^\(\d+[A-Z]?\)\s*$", line.strip()):
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reformat raw Uganda legislation into the TruthLens house style."
    )
    parser.add_argument("--target", nargs="+", default=["all"],
                        help="target name(s) or 'all'")
    parser.add_argument("--check", action="store_true",
                        help="report what would change without writing")
    parser.add_argument("--no-backup", action="store_true",
                        help="do not write a .bak copy")
    parser.add_argument("--force", action="store_true",
                        help="re-run even if the file already looks converted")
    args = parser.parse_args(argv)

    names = sorted(TARGETS)
    if args.target != ["all"]:
        unknown = [t for t in args.target if t not in TARGETS]
        if unknown:
            print(f"error: unknown target(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
        names = sorted(set(args.target))

    failures = 0
    for name in names:
        path, transform = TARGETS[name]
        if not path.exists() and path.suffix == ".md":
            print(f"skip  {name}: missing {path.name}")
            continue
        if _already_done(path) and not args.force:
            print(f"ok    {name}: already converted (--force to rerun)")
            continue
        src = path
        if name == "income_tax_act":
            src = path.with_suffix(path.suffix + ".bak")
            if not src.exists():
                print(f"FAIL  {name}: missing source {src.name}")
                failures += 1
                continue
        raw = src.read_text(encoding="utf-8")
        try:
            converted = transform(raw)
        except ValueError as exc:
            print(f"FAIL  {name}: {exc}")
            failures += 1
            continue
        if args.check:
            if converted == raw:
                print(f"ok    {name}: no change")
            else:
                print(f"would change  {name}")
            continue
        if not args.no_backup:
            if name == "income_tax_act":
                print(f"note  {name}: '--no-backup' implied (source is {src.name})")
            else:
                shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
        path.write_text(converted, encoding="utf-8")
        print(f"formatted  {name} ({len(raw.splitlines())} -> {len(converted.splitlines())} lines)")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())