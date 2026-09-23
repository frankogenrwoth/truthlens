#!/usr/bin/env python3
"""Convert raw TruthLens corpus documents into processed Markdown files.

Supported input formats:
    - HTML / HTM
    - PDF
    - TXT
    - Markdown

Raw documents are read from:

    knowledge/raw/

Converted Markdown documents are written to:

    knowledge/processed/

The relative directory structure is preserved. For example:

    knowledge/raw/education/TL-001_document.pdf

becomes:

    knowledge/processed/education/TL-001_document.md

PDF conversion first uses PyMuPDF for normal text extraction. If a PDF does
not contain enough useful extractable text, Tesseract OCR is used as a
fallback for scanned or image-only documents.
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path

import pymupdf
import pytesseract
from bs4 import BeautifulSoup
from PIL import Image


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parents[1]

DEFAULT_RAW_ROOT = ROOT_DIR / "knowledge" / "raw"

DEFAULT_PROCESSED_ROOT = ROOT_DIR / "knowledge" / "processed"


# ---------------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------------

SUPPORTED_EXTENSIONS = {
    ".html",
    ".htm",
    ".pdf",
    ".txt",
    ".md",
}


def clean_text(value: str) -> str:
    """Normalize repeated whitespace while preserving readable text."""
    return " ".join(str(value).split())


def fallback_title_from_path(path: Path) -> str:
    """Generate a readable fallback title from a source filename."""
    return path.stem.replace("_", " ").strip()


# ---------------------------------------------------------------------------
# HTML conversion
# ---------------------------------------------------------------------------

def html_to_markdown(
    html_text: str,
    fallback_title: str | None = None,
) -> str:
    """Convert HTML content into simple structured Markdown."""

    soup = BeautifulSoup(html_text, "html.parser")

    title = fallback_title

    if soup.title and soup.title.get_text(" ", strip=True):
        title = soup.title.get_text(" ", strip=True)

    if not title:
        heading = soup.find("h1")

        if heading:
            title = clean_text(
                heading.get_text(" ", strip=True)
            )

    blocks: list[str] = []

    if title:
        blocks.append(f"# {title}")

    content_root = soup.find("main") or soup.body or soup

    nodes = content_root.find_all(
        [
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "p",
            "ul",
            "ol",
            "li",
            "blockquote",
            "pre",
        ]
    )

    for node in nodes:

        if node.name in {
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
        }:
            level = int(node.name[1])

            text = clean_text(
                node.get_text(" ", strip=True)
            )

            if text:
                blocks.append(
                    f"{'#' * level} {text}"
                )

        elif node.name == "p":
            text = clean_text(
                node.get_text(" ", strip=True)
            )

            if text:
                blocks.append(text)

        elif node.name in {"ul", "ol"}:
            items: list[str] = []

            for item in node.find_all(
                "li",
                recursive=False,
            ):
                text = clean_text(
                    item.get_text(
                        " ",
                        strip=True,
                    )
                )

                if text:
                    items.append(f"- {text}")

            if items:
                blocks.extend(items)

        elif node.name == "blockquote":
            text = clean_text(
                node.get_text(" ", strip=True)
            )

            if text:
                blocks.append(f"> {text}")

        elif node.name == "pre":
            text = node.get_text(
                "\n",
                strip=True,
            )

            if text:
                blocks.append(
                    f"```\n{text}\n```"
                )

    # Fallback when no structured HTML blocks were found.
    if not blocks:
        text = clean_text(
            soup.get_text(" ", strip=True)
        )

        if text:
            blocks.append(text)

    return "\n\n".join(blocks).strip() + "\n"


# ---------------------------------------------------------------------------
# PDF conversion
# ---------------------------------------------------------------------------

def _extract_pdf_text(
    document: pymupdf.Document,
) -> list[str]:
    """Extract readable text directly from PDF pages using PyMuPDF."""

    pages: list[str] = []

    for page in document:
        raw_text = page.get_text("text")

        if not raw_text:
            continue

        raw_text = raw_text.strip()

        if not raw_text:
            continue

        lines: list[str] = []

        for line in raw_text.splitlines():
            cleaned = clean_text(line)

            if cleaned:
                lines.append(cleaned)

        if not lines:
            continue

        page_text = "\n\n".join(lines).strip()

        if page_text:
            pages.append(page_text)

    return pages


def _ocr_pdf_pages(
    document: pymupdf.Document,
) -> list[str]:
    """Extract text from scanned/image-only PDF pages using Tesseract OCR."""

    pages: list[str] = []

    total_pages = len(document)

    for page_number, page in enumerate(
        document,
        start=1,
    ):
        print(
            f"  OCR page {page_number}/{total_pages}...",
            flush=True,
        )

        # Render the PDF page at approximately 300 DPI.
        # PDF coordinates use 72 DPI, so 300 / 72 gives the scale factor.
        matrix = pymupdf.Matrix(
            300 / 72,
            300 / 72,
        )

        pixmap = page.get_pixmap(
            matrix=matrix,
            alpha=False,
        )

        image_bytes = pixmap.tobytes("png")

        image = Image.open(
            io.BytesIO(image_bytes)
        )

        try:
            raw_text = pytesseract.image_to_string(
                image,
                lang="eng",
            )
        finally:
            image.close()

        if not raw_text:
            continue

        lines: list[str] = []

        for line in raw_text.splitlines():
            cleaned = clean_text(line)

            if cleaned:
                lines.append(cleaned)

        if not lines:
            continue

        page_text = "\n\n".join(lines).strip()

        if page_text:
            pages.append(page_text)

    return pages


def _count_words(pages: list[str]) -> int:
    """Return the approximate number of words in extracted PDF pages."""

    return sum(
        len(page.split())
        for page in pages
    )


def pdf_to_markdown(
    pdf_path: Path,
    fallback_title: str | None = None,
) -> str:
    """Convert a PDF into Markdown.

    Normal PyMuPDF text extraction is attempted first.

    If fewer than 20 words can be extracted, the document is treated as
    potentially scanned or image-only and Tesseract OCR is used as a
    fallback.

    A ValueError is raised if neither method produces enough usable text.
    """

    document = pymupdf.open(pdf_path)

    try:
        title = fallback_title

        # Try PDF metadata first.
        metadata = document.metadata or {}

        metadata_title = clean_text(
            metadata.get("title", "")
        )

        if metadata_title:
            title = metadata_title

        if not title:
            title = fallback_title_from_path(
                pdf_path
            )

        # ------------------------------------------------------------------
        # Attempt 1: normal PDF text extraction
        # ------------------------------------------------------------------

        pages = _extract_pdf_text(document)

        word_count = _count_words(pages)

        extraction_method = "direct"

        # ------------------------------------------------------------------
        # Attempt 2: OCR fallback
        # ------------------------------------------------------------------

        if word_count < 20:
            print(
                f"PDF has insufficient extractable text "
                f"({word_count} words); using OCR fallback: "
                f"{pdf_path.name}",
                flush=True,
            )

            pages = _ocr_pdf_pages(document)

            word_count = _count_words(pages)

            extraction_method = "ocr"

        # ------------------------------------------------------------------
        # Validate extraction result
        # ------------------------------------------------------------------

        if not pages or word_count < 10:
            raise ValueError(
                f"No usable text could be extracted from PDF: "
                f"{pdf_path}. Direct extraction and OCR did not "
                f"produce sufficient readable content."
            )

        blocks: list[str] = []

        if title:
            blocks.append(f"# {title}")

        blocks.extend(pages)

        print(
            f"  PDF converted using {extraction_method} extraction "
            f"({word_count} words): {pdf_path.name}",
            flush=True,
        )

        return "\n\n".join(blocks).strip() + "\n"

    finally:
        document.close()


# ---------------------------------------------------------------------------
# Individual file conversion
# ---------------------------------------------------------------------------

def convert_file(
    source_path: Path,
    raw_root: Path,
    processed_root: Path,
    overwrite: bool = False,
    dry_run: bool = False,
) -> Path | None:
    """Convert one supported corpus source into Markdown."""

    relative_path = source_path.relative_to(
        raw_root
    )

    output_path = (
        processed_root
        / relative_path.parent
        / f"{source_path.stem}.md"
    )

    if (
        output_path.exists()
        and not overwrite
        and not dry_run
    ):
        return output_path

    if dry_run:
        return output_path

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    suffix = source_path.suffix.lower()

    fallback_title = fallback_title_from_path(
        source_path
    )

    if suffix in {".html", ".htm"}:

        content = html_to_markdown(
            source_path.read_text(
                encoding="utf-8",
                errors="replace",
            ),
            fallback_title=fallback_title,
        )

    elif suffix == ".pdf":

        content = pdf_to_markdown(
            source_path,
            fallback_title=fallback_title,
        )

    elif suffix in {".txt", ".md"}:

        content = source_path.read_text(
            encoding="utf-8",
            errors="replace",
        )

    else:

        raise ValueError(
            f"Unsupported corpus file format: "
            f"{source_path}"
        )

    output_path.write_text(
        content,
        encoding="utf-8",
    )

    return output_path


# ---------------------------------------------------------------------------
# Corpus conversion
# ---------------------------------------------------------------------------

def convert_corpus(
    raw_root: Path | str = DEFAULT_RAW_ROOT,
    processed_root: Path | str = DEFAULT_PROCESSED_ROOT,
    overwrite: bool = False,
    dry_run: bool = False,
) -> list[Path]:
    """Convert all supported raw corpus files into Markdown."""

    raw_root = Path(raw_root)

    processed_root = Path(processed_root)

    if not raw_root.exists():
        raise FileNotFoundError(
            f"Raw corpus root not found: "
            f"{raw_root}"
        )

    converted: list[Path] = []

    failed: list[tuple[Path, str]] = []

    for source in sorted(
        raw_root.rglob("*")
    ):
        if not source.is_file():
            continue

        if (
            source.suffix.lower()
            not in SUPPORTED_EXTENSIONS
        ):
            continue

        try:
            output_path = convert_file(
                source,
                raw_root,
                processed_root,
                overwrite=overwrite,
                dry_run=dry_run,
            )

            if output_path is not None:
                converted.append(
                    output_path
                )

        except Exception as exc:
            failed.append(
                (
                    source,
                    str(exc),
                )
            )

            print(
                f"WARNING: failed to convert "
                f"{source}: {exc}"
            )

    if failed:
        print(
            f"\n{len(failed)} file(s) "
            "could not be converted:"
        )

        for source, error in failed:
            print(
                f"- {source}: {error}"
            )

    return converted


# ---------------------------------------------------------------------------
# Command-line entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Convert downloaded raw corpus files "
            "into Markdown under the processed "
            "knowledge store."
        )
    )

    parser.add_argument(
        "--raw-root",
        type=Path,
        default=DEFAULT_RAW_ROOT,
        help=(
            "Directory containing downloaded "
            "raw corpus files."
        ),
    )

    parser.add_argument(
        "--processed-root",
        type=Path,
        default=DEFAULT_PROCESSED_ROOT,
        help=(
            "Directory where converted Markdown "
            "files should be stored."
        ),
    )

    parser.add_argument(
        "--overwrite",
        action="store_true",
        help=(
            "Overwrite existing Markdown files "
            "if they already exist."
        ),
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Preview what would be converted "
            "without writing files."
        ),
    )

    args = parser.parse_args()

    converted = convert_corpus(
        args.raw_root,
        args.processed_root,
        overwrite=args.overwrite,
        dry_run=args.dry_run,
    )

    action = (
        "Would convert"
        if args.dry_run
        else "Converted"
    )

    print(
        f"\n{action} {len(converted)} file(s) "
        f"into Markdown under "
        f"{args.processed_root}"
    )

    for path in converted[:10]:
        print(f"- {path}")

    if len(converted) > 10:
        print(
            f"... and "
            f"{len(converted) - 10} more"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())