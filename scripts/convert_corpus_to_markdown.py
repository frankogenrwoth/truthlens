#!/usr/bin/env python3
"""Convert raw corpus documents into Markdown files under the processed store."""

from __future__ import annotations

import argparse
from pathlib import Path

from bs4 import BeautifulSoup

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_RAW_ROOT = ROOT_DIR / "knowledge" / "raw"
DEFAULT_PROCESSED_ROOT = ROOT_DIR / "knowledge" / "processed"


def clean_text(value: str) -> str:
    return " ".join(str(value).split())


def html_to_markdown(html_text: str, fallback_title: str | None = None) -> str:
    soup = BeautifulSoup(html_text, "html.parser")

    title = fallback_title
    if soup.title and soup.title.get_text(" ", strip=True):
        title = soup.title.get_text(" ", strip=True)
    if not title:
        heading = soup.find("h1")
        if heading:
            title = clean_text(heading.get_text(" ", strip=True))

    blocks: list[str] = []
    if title:
        blocks.append(f"# {title}")

    content_root = soup.find("main") or soup.body or soup
    for node in content_root.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "li", "blockquote", "pre"]):
        if node.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = int(node.name[1])
            text = clean_text(node.get_text(" ", strip=True))
            if text:
                blocks.append(f"{'#' * level} {text}")
        elif node.name == "p":
            text = clean_text(node.get_text(" ", strip=True))
            if text:
                blocks.append(text)
        elif node.name in {"ul", "ol"}:
            items: list[str] = []
            for item in node.find_all("li", recursive=False):
                text = clean_text(item.get_text(" ", strip=True))
                if text:
                    items.append(f"- {text}")
            if items:
                blocks.extend(items)
        elif node.name == "blockquote":
            text = clean_text(node.get_text(" ", strip=True))
            if text:
                blocks.append(f"> {text}")
        elif node.name == "pre":
            text = node.get_text("\n", strip=True)
            if text:
                blocks.append(f"```\n{text}\n```")

    if not blocks:
        text = clean_text(soup.get_text(" ", strip=True))
        if text:
            blocks.append(text)

    return "\n\n".join(blocks).strip() + "\n"


def convert_file(source_path: Path, raw_root: Path, processed_root: Path, overwrite: bool = False, dry_run: bool = False) -> Path | None:
    relative_path = source_path.relative_to(raw_root)
    output_path = processed_root / relative_path.parent / f"{source_path.stem}.md"

    if output_path.exists() and not overwrite and not dry_run:
        return output_path

    if dry_run:
        return output_path

    output_path.parent.mkdir(parents=True, exist_ok=True)

    if source_path.suffix.lower() in {".html", ".htm"}:
        content = html_to_markdown(source_path.read_text(encoding="utf-8", errors="replace"), fallback_title=source_path.stem.replace("_", " "))
    elif source_path.suffix.lower() in {".txt", ".md"}:
        content = source_path.read_text(encoding="utf-8", errors="replace")
    else:
        content = (
            f"# {source_path.stem}\n\n"
            "This source was downloaded in a format that is not directly converted to HTML.\n\n"
            "The original file remains under the raw corpus store."
        )

    output_path.write_text(content, encoding="utf-8")
    return output_path


def convert_corpus(
    raw_root: Path | str = DEFAULT_RAW_ROOT,
    processed_root: Path | str = DEFAULT_PROCESSED_ROOT,
    overwrite: bool = False,
    dry_run: bool = False,
) -> list[Path]:
    raw_root = Path(raw_root)
    processed_root = Path(processed_root)

    if not raw_root.exists():
        raise FileNotFoundError(f"Raw corpus root not found: {raw_root}")

    converted: list[Path] = []
    for source in sorted(raw_root.rglob("*")):
        if not source.is_file():
            continue
        if source.suffix.lower() not in {".html", ".htm", ".txt", ".md"}:
            continue
        output_path = convert_file(source, raw_root, processed_root, overwrite=overwrite, dry_run=dry_run)
        if output_path is not None:
            converted.append(output_path)

    return converted


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert downloaded raw corpus files into Markdown under the processed knowledge store.")
    parser.add_argument("--raw-root", type=Path, default=DEFAULT_RAW_ROOT, help="Directory containing the downloaded raw corpus files.")
    parser.add_argument("--processed-root", type=Path, default=DEFAULT_PROCESSED_ROOT, help="Directory where Markdown files should be stored.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing Markdown files if they already exist.")
    parser.add_argument("--dry-run", action="store_true", help="Preview what would be converted without writing files.")
    args = parser.parse_args()

    converted = convert_corpus(args.raw_root, args.processed_root, overwrite=args.overwrite, dry_run=args.dry_run)
    action = "Would convert" if args.dry_run else "Converted"
    print(f"{action} {len(converted)} file(s) into Markdown under {args.processed_root}")
    for path in converted[:10]:
        print(f"- {path}")
    if len(converted) > 10:
        print(f"... and {len(converted) - 10} more")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
