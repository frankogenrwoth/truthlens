#!/usr/bin/env python3
"""Download the approved TruthLens corpus documents into the project raw-store.

The script reads the CSV source register in `knowledge/corpus/` and saves each
approved document under the matching area folder in `knowledge/raw/` using a
traceable Doc_ID + title naming convention.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT_DIR = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT_DIR / "knowledge" / "corpus" / "Corpus_Source_Register.csv"
RAW_ROOT = ROOT_DIR / "knowledge" / "raw"
USER_AGENT = "TruthLens-Corpus-Fetcher/1.0"
CATEGORY_ALIASES = {
    "public_services_scams": "scams_public_services",
    "scams_public_services": "scams_public_services",
    "fact_checks_scams": "fact_checks",
    "scams_fact_checks": "fact_checks",
}


def build_session() -> requests.Session:
    session = requests.Session()
    retries = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods={"GET"},
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/pdf,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    return session


def sanitize_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned.strip("._") or "document"


def sanitize_area(value: str) -> str:
    text = (value or "uncategorized").strip()
    if not text:
        return "uncategorized"

    normalized = sanitize_name(text).lower()
    return CATEGORY_ALIASES.get(normalized, normalized)


def infer_extension_from_url(url: str) -> str:
    path = (urlparse(url).path or "").lower()
    if path.endswith(".pdf"):
        return ".pdf"
    if path.endswith(".docx"):
        return ".docx"
    if path.endswith(".txt"):
        return ".txt"
    if path.endswith(".html") or path.endswith(".htm"):
        return ".html"
    return ".bin"


def infer_extension_from_response(response: requests.Response, url: str) -> str:
    content_type = (response.headers.get("Content-Type") or "").lower()
    if "pdf" in content_type:
        return ".pdf"
    if "html" in content_type:
        return ".html"
    if "text/plain" in content_type:
        return ".txt"

    content_disposition = response.headers.get("Content-Disposition") or ""
    if "filename=" in content_disposition:
        match = re.search(r"filename\s*=\s*['\"]?([^'\";]+)", content_disposition, re.I)
        if match:
            filename = match.group(1)
            suffix = Path(filename).suffix.lower()
            if suffix:
                return suffix

    return infer_extension_from_url(url)


def build_local_name(doc_id: str, title: str, url: str, response: requests.Response | None = None) -> str:
    base = f"{doc_id}_{title}" if doc_id else title
    sanitized = sanitize_name(base)
    ext = infer_extension_from_response(response, url) if response is not None else infer_extension_from_url(url)
    return f"{sanitized}{ext}"


def download_document(session: requests.Session, url: str, save_path: Path) -> requests.Response:
    last_error: Exception | None = None
    for verify_ssl in (True, False):
        try:
            response = session.get(
                url,
                timeout=45,
                allow_redirects=True,
                verify=verify_ssl,
            )
            response.raise_for_status()
            save_path.parent.mkdir(parents=True, exist_ok=True)
            save_path.write_bytes(response.content)
            return response
        except requests.exceptions.SSLError as exc:
            last_error = exc
            if verify_ssl:
                continue
        except requests.exceptions.RequestException as exc:
            last_error = exc
            if verify_ssl:
                continue
            raise

    if last_error is not None:
        raise last_error
    raise RuntimeError(f"Failed to fetch URL: {url}")


def load_rows(csv_path: Path) -> list[dict[str, str]]:
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader)


def write_rows(csv_path: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> None:
    temp_path = csv_path.with_suffix(".csv.tmp")
    with temp_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temp_path, csv_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Download approved TruthLens corpus documents into the raw knowledge store.")
    parser.add_argument("--limit", type=int, default=None, help="Process only the first N rows.")
    parser.add_argument("--dry-run", action="store_true", help="Preview the target files without downloading them.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite files already present in the raw store.")
    args = parser.parse_args()

    if not CSV_PATH.exists():
        raise FileNotFoundError(f"CSV source register not found: {CSV_PATH}")

    rows = load_rows(CSV_PATH)
    if not rows:
        print("No rows found in the corpus registry.")
        return 0

    session = build_session()
    if args.limit is not None:
        rows = rows[: args.limit]

    fieldnames = list(rows[0].keys())
    if "Local File Name" not in fieldnames:
        fieldnames.append("Local File Name")

    processed = 0
    downloaded = 0
    failed = 0

    for row in rows:
        doc_id = (row.get("Doc_ID") or "unknown").strip()
        title = (row.get("Title") or doc_id).strip()
        url = (row.get("Source URL") or "").strip()
        area = (row.get("Corpus Area") or "uncategorized").strip()

        if not url:
            print(f"[SKIP] {doc_id}: missing source URL")
            continue

        area_dir = RAW_ROOT / sanitize_area(area)
        area_dir.mkdir(parents=True, exist_ok=True)

        if args.dry_run:
            preview = build_local_name(doc_id, title, url)
            print(f"[DRY RUN] {doc_id} -> {area_dir / preview}")
            processed += 1
            continue

        try:
            # Some sites block default Python requests. We retry with a browser-like
            # user agent and, if necessary, disable certificate verification for
            # sites that have broken local trust chains.
            for attempt in range(1, 4):
                try:
                    response = session.get(
                        url,
                        timeout=45,
                        allow_redirects=True,
                        verify=True,
                    )
                    response.raise_for_status()
                    break
                except requests.exceptions.SSLError:
                    response = session.get(
                        url,
                        timeout=45,
                        allow_redirects=True,
                        verify=False,
                    )
                    response.raise_for_status()
                    break
                except requests.exceptions.RequestException as exc:
                    if attempt == 3:
                        raise exc
                    time.sleep(0.5 * attempt)

            file_name = build_local_name(doc_id, title, url, response)
            save_path = area_dir / file_name

            if save_path.exists() and not args.overwrite:
                print(f"[EXISTS] {doc_id}: {save_path.name} already downloaded")
                row["Local File Name"] = save_path.name
                processed += 1
                continue

            save_path.write_bytes(response.content)
            row["Local File Name"] = save_path.name
            print(f"[OK] {doc_id}: {save_path}")
            downloaded += 1
        except Exception as exc:  # pragma: no cover - download failures are expected during development
            print(f"[FAIL] {doc_id}: {exc}")
            failed += 1

        processed += 1

    if not args.dry_run:
        try:
            write_rows(CSV_PATH, rows, fieldnames)
        except PermissionError as exc:
            print(
                f"[WARN] Could not update {CSV_PATH.name}: the file is locked by another process. "
                f"Downloaded corpus files were saved locally, but the CSV metadata was not updated. ({exc})"
            )
        else:
            print(f"Processed: {processed} | Downloaded: {downloaded} | Failed: {failed}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
