#!/usr/bin/env python3
"""Download approved TruthLens corpus sources into the raw knowledge store.

The script reads the CSV source register in ``knowledge/corpus/`` and saves
each approved source under the matching corpus-area folder in
``knowledge/raw/``.

For normal web pages, the HTML page itself is stored.

For document landing pages that expose an explicit official-document download
link, the fetcher follows that link and stores the actual downloadable
document instead of indexing the landing-page shell.

Local filenames use the traceable convention:

    <Doc_ID>_<Title>.<extension>
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# ---------------------------------------------------------------------------
# Paths and configuration
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parents[1]

CSV_PATH = (
    ROOT_DIR
    / "knowledge"
    / "corpus"
    / "Corpus_Source_Register.csv"
)

RAW_ROOT = ROOT_DIR / "knowledge" / "raw"

USER_AGENT = "TruthLens-Corpus-Fetcher/1.1"


CATEGORY_ALIASES = {
    "public_services_scams": "scams_public_services",
    "scams_public_services": "scams_public_services",
    "fact_checks_scams": "fact_checks",
    "scams_fact_checks": "fact_checks",
}


# ---------------------------------------------------------------------------
# HTTP session
# ---------------------------------------------------------------------------

def build_session() -> requests.Session:
    """Create a requests session with retries and corpus-friendly headers."""

    session = requests.Session()

    retries = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=[
            429,
            500,
            502,
            503,
            504,
        ],
        allowed_methods={"GET"},
        raise_on_status=False,
    )

    adapter = HTTPAdapter(
        max_retries=retries
    )

    session.mount(
        "http://",
        adapter,
    )

    session.mount(
        "https://",
        adapter,
    )

    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": (
                "text/html,"
                "application/pdf,"
                "application/xhtml+xml,"
                "application/octet-stream,"
                "*/*;q=0.8"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
    )

    return session


def fetch_response(
    session: requests.Session,
    url: str,
) -> requests.Response:
    """Fetch one URL with retries and SSL fallback."""

    last_error: Exception | None = None

    for attempt in range(1, 4):

        try:
            response = session.get(
                url,
                timeout=45,
                allow_redirects=True,
                verify=True,
            )

            response.raise_for_status()

            return response

        except requests.exceptions.SSLError as exc:
            last_error = exc

            # Some approved public-sector sites occasionally have
            # certificate-chain problems. Retry without local certificate
            # verification only after the normal verified request fails.
            try:
                response = session.get(
                    url,
                    timeout=45,
                    allow_redirects=True,
                    verify=False,
                )

                response.raise_for_status()

                return response

            except requests.exceptions.RequestException as inner_exc:
                last_error = inner_exc

        except requests.exceptions.RequestException as exc:
            last_error = exc

        if attempt < 3:
            time.sleep(
                0.5 * attempt
            )

    if last_error is not None:
        raise last_error

    raise RuntimeError(
        f"Failed to fetch URL: {url}"
    )


# ---------------------------------------------------------------------------
# Filename helpers
# ---------------------------------------------------------------------------

def sanitize_name(value: str) -> str:
    """Create a filesystem-safe source filename."""

    cleaned = re.sub(
        r"[^A-Za-z0-9._-]+",
        "_",
        value.strip(),
    )

    cleaned = re.sub(
        r"_+",
        "_",
        cleaned,
    )

    return (
        cleaned.strip("._")
        or "document"
    )


def sanitize_area(value: str) -> str:
    """Normalize a corpus-area name."""

    text = (
        value
        or "uncategorized"
    ).strip()

    if not text:
        return "uncategorized"

    normalized = sanitize_name(
        text
    ).lower()

    return CATEGORY_ALIASES.get(
        normalized,
        normalized,
    )


def infer_extension_from_url(
    url: str,
) -> str:
    """Infer a likely extension from a URL path."""

    path = (
        urlparse(url).path
        or ""
    ).lower()

    if path.endswith(".pdf"):
        return ".pdf"

    if path.endswith(".docx"):
        return ".docx"

    if path.endswith(".doc"):
        return ".doc"

    if path.endswith(".txt"):
        return ".txt"

    if (
        path.endswith(".html")
        or path.endswith(".htm")
    ):
        return ".html"

    return ".bin"


def _extension_from_content_disposition(
    response: requests.Response,
) -> str | None:
    """Return a filename extension from Content-Disposition when available."""

    content_disposition = (
        response.headers.get(
            "Content-Disposition"
        )
        or ""
    )

    if not content_disposition:
        return None

    match = re.search(
        r"filename\*?\s*=\s*(?:UTF-8''|)['\"]?([^'\";]+)",
        content_disposition,
        re.I,
    )

    if not match:
        return None

    filename = match.group(1).strip()

    suffix = Path(
        filename
    ).suffix.lower()

    return suffix or None


def infer_extension_from_response(
    response: requests.Response,
    url: str,
) -> str:
    """Infer the stored file extension from HTTP metadata and URL."""

    content_type = (
        response.headers.get(
            "Content-Type"
        )
        or ""
    ).lower()

    # Content-Disposition is especially useful for download endpoints
    # whose URLs do not end in .pdf/.docx/etc.
    disposition_extension = (
        _extension_from_content_disposition(
            response
        )
    )

    if disposition_extension:
        return disposition_extension

    if "application/pdf" in content_type:
        return ".pdf"

    if (
        "text/html" in content_type
        or "application/xhtml+xml"
        in content_type
    ):
        return ".html"

    if "text/plain" in content_type:
        return ".txt"

    if (
        "application/vnd.openxmlformats-officedocument."
        "wordprocessingml.document"
        in content_type
    ):
        return ".docx"

    if "application/msword" in content_type:
        return ".doc"

    # Some servers incorrectly return generic binary MIME types.
    # Check for a PDF signature before relying on the URL.
    if response.content.startswith(b"%PDF-"):
        return ".pdf"

    return infer_extension_from_url(
        response.url or url
    )


def build_local_name(
    doc_id: str,
    title: str,
    url: str,
    response: requests.Response | None = None,
) -> str:
    """Build the traceable local corpus filename."""

    base = (
        f"{doc_id}_{title}"
        if doc_id
        else title
    )

    sanitized = sanitize_name(
        base
    )

    if response is not None:
        extension = infer_extension_from_response(
            response,
            url,
        )
    else:
        extension = infer_extension_from_url(
            url
        )

    return (
        f"{sanitized}"
        f"{extension}"
    )


# ---------------------------------------------------------------------------
# Landing-page resolution
# ---------------------------------------------------------------------------

def is_html_response(
    response: requests.Response,
) -> bool:
    """Return True when the response represents an HTML document."""

    content_type = (
        response.headers.get(
            "Content-Type"
        )
        or ""
    ).lower()

    if (
        "text/html" in content_type
        or "application/xhtml+xml"
        in content_type
    ):
        return True

    # Some sites omit or misconfigure Content-Type.
    prefix = response.content[
        :1000
    ].lstrip().lower()

    return (
        prefix.startswith(b"<!doctype html")
        or prefix.startswith(b"<html")
    )


def find_official_download_url(
    response: requests.Response,
) -> str | None:
    """Find an explicit official-document download link in an HTML page.

    This is deliberately conservative. We do not follow arbitrary PDF links
    or every anchor on the page.

    A candidate must look explicitly like a document download, for example:

        <a href="/download/example?download=1" download>
            Download Official Document
        </a>

    This protects ordinary article pages from being replaced by unrelated
    attachments.
    """

    if not is_html_response(
        response
    ):
        return None

    try:
        html_text = response.text

        soup = BeautifulSoup(
            html_text,
            "html.parser",
        )

    except Exception:
        return None

    candidates: list[
        tuple[int, str]
    ] = []

    for anchor in soup.find_all(
        "a",
        href=True,
    ):
        href = (
            anchor.get("href")
            or ""
        ).strip()

        if not href:
            continue

        text = " ".join(
            anchor.stripped_strings
        ).strip().lower()

        href_lower = href.lower()

        has_download_attribute = (
            anchor.has_attr("download")
        )

        explicit_download_path = (
            "/download/" in href_lower
        )

        explicit_download_query = (
            "download=1" in href_lower
        )

        official_document_text = (
            "download official document"
            in text
        )

        download_text = (
            text.startswith("download ")
            or text == "download"
        )

        score = 0

        if official_document_text:
            score += 5

        if has_download_attribute:
            score += 4

        if explicit_download_path:
            score += 3

        if explicit_download_query:
            score += 2

        if download_text:
            score += 1

        # Require strong evidence that this is the document represented
        # by the landing page rather than an unrelated link.
        if score < 5:
            continue

        absolute_url = urljoin(
            response.url,
            href,
        )

        candidates.append(
            (
                score,
                absolute_url,
            )
        )

    if not candidates:
        return None

    # Highest-confidence candidate first. Python's sort is deterministic,
    # so equally scored links retain predictable ordering.
    candidates.sort(
        key=lambda item: item[0],
        reverse=True,
    )

    return candidates[0][1]


def resolve_source_response(
    session: requests.Session,
    source_url: str,
    source_response: requests.Response,
    doc_id: str,
) -> tuple[
    requests.Response,
    str,
    bool,
]:
    """Resolve an HTML landing page to its official document when appropriate.

    Returns:
        response:
            The response whose bytes should be stored.

        resolved_url:
            The final source/download URL associated with that response.

        was_resolved:
            True when an HTML landing page was replaced by an official
            downloadable document.
    """

    download_url = find_official_download_url(
        source_response
    )

    if not download_url:
        return (
            source_response,
            source_response.url
            or source_url,
            False,
        )

    print(
        f"[RESOLVE] {doc_id}: "
        "landing page -> official document"
    )

    document_response = fetch_response(
        session,
        download_url,
    )

    # Safety check:
    # if the supposed download simply redirects back to another ordinary
    # HTML page, do not silently replace the original source with it.
    if is_html_response(
        document_response
    ):
        nested_download_url = (
            find_official_download_url(
                document_response
            )
        )

        if (
            nested_download_url
            and nested_download_url
            != download_url
        ):
            document_response = (
                fetch_response(
                    session,
                    nested_download_url,
                )
            )

            download_url = (
                nested_download_url
            )

    # Only accept the resolved response when it appears to be a real
    # non-HTML document.
    if is_html_response(
        document_response
    ):
        print(
            f"[WARN] {doc_id}: explicit download link "
            "returned HTML; keeping original landing page"
        )

        return (
            source_response,
            source_response.url
            or source_url,
            False,
        )

    return (
        document_response,
        document_response.url
        or download_url,
        True,
    )


# ---------------------------------------------------------------------------
# Existing-file management
# ---------------------------------------------------------------------------

def matching_doc_files(
    area_dir: Path,
    doc_id: str,
) -> list[Path]:
    """Return existing raw files belonging to one Doc_ID."""

    safe_doc_id = sanitize_name(
        doc_id
    )

    return sorted(
        path
        for path in area_dir.glob(
            f"{safe_doc_id}_*"
        )
        if path.is_file()
    )


def remove_obsolete_doc_files(
    area_dir: Path,
    doc_id: str,
    keep_path: Path,
) -> None:
    """Remove stale versions of one Doc_ID after a successful replacement."""

    for existing in matching_doc_files(
        area_dir,
        doc_id,
    ):
        try:
            same_file = (
                existing.resolve()
                == keep_path.resolve()
            )
        except OSError:
            same_file = (
                existing == keep_path
            )

        if same_file:
            continue

        existing.unlink()

        print(
            f"[REMOVE] {doc_id}: "
            f"obsolete {existing.name}"
        )


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------

def load_rows(
    csv_path: Path,
) -> list[dict[str, str]]:
    """Load the corpus source register."""

    with csv_path.open(
        "r",
        encoding="utf-8",
        newline="",
    ) as handle:
        reader = csv.DictReader(
            handle
        )

        return list(reader)


def write_rows(
    csv_path: Path,
    rows: list[dict[str, str]],
    fieldnames: list[str],
) -> None:
    """Atomically update the corpus source register."""

    temp_path = csv_path.with_suffix(
        ".csv.tmp"
    )

    with temp_path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fieldnames,
        )

        writer.writeheader()

        writer.writerows(
            rows
        )

    os.replace(
        temp_path,
        csv_path,
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Download approved TruthLens corpus "
            "sources into the raw knowledge store."
        )
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help=(
            "Process only the first N rows."
        ),
    )

    parser.add_argument(
        "--doc-id",
        action="append",
        default=None,
        help=(
            "Process only the specified Doc_ID. "
            "May be supplied multiple times."
        ),
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Preview target sources without "
            "downloading them."
        ),
    )

    parser.add_argument(
        "--overwrite",
        action="store_true",
        help=(
            "Re-fetch selected sources and replace "
            "obsolete raw files for the same Doc_ID."
        ),
    )

    args = parser.parse_args()

    if not CSV_PATH.exists():
        raise FileNotFoundError(
            f"CSV source register not found: "
            f"{CSV_PATH}"
        )

    all_rows = load_rows(
        CSV_PATH
    )

    if not all_rows:
        print(
            "No rows found in the corpus registry."
        )
        return 0

    fieldnames = list(
        all_rows[0].keys()
    )

    if (
        "Local File Name"
        not in fieldnames
    ):
        fieldnames.append(
            "Local File Name"
        )

    selected_doc_ids: set[str] | None = None

    if args.doc_id:
        selected_doc_ids = {
            value.strip()
            for value in args.doc_id
            if value.strip()
        }

    selected_rows = [
        row
        for row in all_rows
        if (
            selected_doc_ids is None
            or (
                row.get("Doc_ID")
                or ""
            ).strip()
            in selected_doc_ids
        )
    ]

    if args.limit is not None:
        selected_rows = (
            selected_rows[
                :args.limit
            ]
        )

    if not selected_rows:
        print(
            "No source-register rows matched "
            "the requested selection."
        )
        return 0

    session = build_session()

    processed = 0
    downloaded = 0
    resolved = 0
    skipped = 0
    failed = 0

    for row in selected_rows:

        doc_id = (
            row.get("Doc_ID")
            or "unknown"
        ).strip()

        title = (
            row.get("Title")
            or doc_id
        ).strip()

        url = (
            row.get("Source URL")
            or ""
        ).strip()

        area = (
            row.get("Corpus Area")
            or "uncategorized"
        ).strip()

        if not url:
            print(
                f"[SKIP] {doc_id}: "
                "missing source URL"
            )

            skipped += 1
            processed += 1
            continue

        area_dir = (
            RAW_ROOT
            / sanitize_area(area)
        )

        area_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        if args.dry_run:
            preview = build_local_name(
                doc_id,
                title,
                url,
            )

            print(
                f"[DRY RUN] {doc_id} -> "
                f"{area_dir / preview}"
            )

            processed += 1
            continue

        # Preserve the old skip behavior for normal runs. If --overwrite is
        # supplied, we deliberately fetch again so that landing pages can be
        # upgraded to their official downloadable documents.
        existing_files = (
            matching_doc_files(
                area_dir,
                doc_id,
            )
        )

        if (
            existing_files
            and not args.overwrite
        ):
            existing = (
                existing_files[0]
            )

            print(
                f"[EXISTS] {doc_id}: "
                f"{existing.name} "
                "already downloaded"
            )

            row["Local File Name"] = (
                existing.name
            )

            skipped += 1
            processed += 1
            continue

        try:
            source_response = (
                fetch_response(
                    session,
                    url,
                )
            )

            (
                final_response,
                final_url,
                was_resolved,
            ) = resolve_source_response(
                session,
                url,
                source_response,
                doc_id,
            )

            file_name = build_local_name(
                doc_id,
                title,
                final_url,
                final_response,
            )

            save_path = (
                area_dir
                / file_name
            )

            # Write the new source before removing the old one. This prevents
            # a failed download from destroying the previously stored corpus
            # source.
            save_path.write_bytes(
                final_response.content
            )

            if args.overwrite:
                remove_obsolete_doc_files(
                    area_dir,
                    doc_id,
                    save_path,
                )

            row["Local File Name"] = (
                save_path.name
            )

            if was_resolved:
                resolved += 1

            print(
                f"[OK] {doc_id}: "
                f"{save_path}"
            )

            downloaded += 1

        except Exception as exc:
            print(
                f"[FAIL] {doc_id}: "
                f"{exc}"
            )

            failed += 1

        processed += 1

    if not args.dry_run:
        try:
            write_rows(
                CSV_PATH,
                all_rows,
                fieldnames,
            )

        except PermissionError as exc:
            print(
                f"[WARN] Could not update "
                f"{CSV_PATH.name}: the file is "
                "locked by another process. "
                "Downloaded corpus files were "
                "saved locally, but the CSV "
                "metadata was not updated. "
                f"({exc})"
            )

    print(
        "\n"
        f"Processed: {processed} | "
        f"Downloaded: {downloaded} | "
        f"Resolved landing pages: {resolved} | "
        f"Skipped: {skipped} | "
        f"Failed: {failed}"
    )

    return (
        1
        if failed
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(
        main()
    )