#!/usr/bin/env python3
"""Inject ``[{metadata}]`` headers into knowledge/corpus/legislations/*.md.

Idempotent: skips a file when it already has the expected ``source_id``.
Does not update Corpus_Source_Register.csv (deferred).

Usage:
    python scripts/add_legislation_metadata.py
    python scripts/add_legislation_metadata.py --check
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.utils.metadata import parse_metadata, set_metadata_header  # noqa: E402

LEGISLATIONS = ROOT / "knowledge" / "corpus" / "legislations"

# Constitution keeps the existing register ID; others are provisional TL-038+.
# Ordered by filename among non-constitution Acts.
METADATA: dict[str, dict[str, str]] = {
    "1995_constitution_of_uganda.md": {
        "source_id": "TL-021",
        "title": "Constitution of the Republic of Uganda – Consolidated at 31 Dec 2023",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/en/akn/ug/act/statute/1995/constitution/eng@2023-12-31",
        "published": "2023-12-31 consolidated",
        "document_type": "Constitution",
        "corpus_area": "Civic & Constitutional",
        "rag_role": "Authoritative reference",
        "credibility_tier": "Tier 1 – Authoritative legal text",
        "selection_rationale": "Supports basic civic facts while legal interpretation remains out of scope.",
    },
    "National_Teachers_Act_2026.md": {
        "source_id": "TL-038",
        "title": "National Teachers Act, 2026 (Act 11 of 2026)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/2026/11",
        "published": "2026",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "acts_of_parliament.md": {
        "source_id": "TL-039",
        "title": "Acts of Parliament Act (Chapter 1)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/2000/16",
        "published": "12 December 2000 (commenced); consolidated to 31 December 2023",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "advocates_act.md": {
        "source_id": "TL-040",
        "title": "Advocates Act (Chapter 295)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/1970/22",
        "published": "21 August 1970 (commenced)",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "bank_of_uganda_act.md": {
        "source_id": "TL-041",
        "title": "Bank of Uganda Act (Chapter 54)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/statute/1993/5",
        "published": "14 May 1993 (commenced); consolidated to 31 December 2023",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "civil_procedure_act.md": {
        "source_id": "TL-042",
        "title": "Civil Procedure Act (Chapter 282)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/ord/1928/1",
        "published": "1 January 1929 (commenced); consolidated to 31 December 2023",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "companies_act.md": {
        "source_id": "TL-043",
        "title": "Companies Act (Chapter 106)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/2012/1",
        "published": "1 July 2013 (commenced); assented 27 August 2012",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "data_protection_act.md": {
        "source_id": "TL-044",
        "title": "Data Protection and Privacy Act (Act 9 of 2019)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/2019/9",
        "published": "25 February 2019 (assented)",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "employments_act.md": {
        "source_id": "TL-045",
        "title": "Employment Act (Chapter 226)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/2006/6",
        "published": "7 August 2006 (commenced); version from 5 June 2026",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "income_tax_act.md": {
        "source_id": "TL-046",
        "title": "Income Tax Act (Chapter 338)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/1997/11",
        "published": "1 July 1997 (commenced)",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "patents_act.md": {
        "source_id": "TL-047",
        "title": "Patents Act (Chapter 216) (repealed)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/1993/10",
        "published": "15 October 1993 (commenced); repealed 1 April 2015",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
    "penal_code_act.md": {
        "source_id": "TL-048",
        "title": "Penal Code Act (Chapter 120)",
        "source_org": "ULII / Laws.Africa",
        "source_url": "https://ulii.org/akn/ug/act/ord/1950/12",
        "published": "15 June 1950 (commenced)",
        "document_type": "Act of Parliament",
        "corpus_area": "civic & constitutional",
        "rag_role": "authoritative reference",
        "credibility_tier": "tier-1-authoritative-legal-text",
        "selection_rationale": "Supports factual citation of statutory provisions without offering legal advice.",
    },
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="report what would change without writing",
    )
    args = parser.parse_args(argv)

    failures = 0
    for name, meta in METADATA.items():
        path = LEGISLATIONS / name
        if not path.exists():
            print(f"FAIL  missing {name}")
            failures += 1
            continue
        text = path.read_text(encoding="utf-8")
        existing, _ = parse_metadata(text)
        if existing.get("source_id") == meta["source_id"]:
            print(f"ok    {name}: already has {meta['source_id']}")
            continue
        updated = set_metadata_header(text, meta)
        if args.check:
            print(f"would write  {name} ({meta['source_id']})")
            continue
        path.write_text(updated, encoding="utf-8")
        print(f"wrote {name} ({meta['source_id']})")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
