# Corpus Source Register

This register is the project documentation view of the approved corpus metadata. The authoritative source of truth is the CSV file in this folder: [Corpus_Source_Register.csv](Corpus_Source_Register.csv).

## Corpus status

- 12 approved sources recorded in the CSV register
- 12 Tier 1 authoritative legal texts (ULII / Laws.Africa)
- Coverage is Civic & Constitutional: Constitution plus selected Acts of Parliament
- Local files live under [`legislations/`](legislations/)

## Data model

The CSV tracks the following fields for each source:

- Document ID
- Title
- Source organisation
- Source URL
- Publication date
- Document type
- Credibility tier
- Corpus area
- RAG role
- Selection rationale
- Related document ID
- Local file name

## Current source inventory overview

| Doc ID | Title | Source | Area | Credibility | Role | Local file |
| ------ | ----- | ------ | ---- | ----------- | ---- | ---------- |
| TL-021 | Constitution of the Republic of Uganda – Consolidated at 31 Dec 2023 | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/1995_constitution_of_uganda.md` |
| TL-038 | National Teachers Act, 2026 (Act 11 of 2026) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/National_Teachers_Act_2026.md` |
| TL-039 | Acts of Parliament Act (Chapter 1) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/acts_of_parliament.md` |
| TL-040 | Advocates Act (Chapter 295) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/advocates_act.md` |
| TL-041 | Bank of Uganda Act (Chapter 54) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/bank_of_uganda_act.md` |
| TL-042 | Civil Procedure Act (Chapter 282) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/civil_procedure_act.md` |
| TL-043 | Companies Act (Chapter 106) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/companies_act.md` |
| TL-044 | Data Protection and Privacy Act (Act 9 of 2019) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/data_protection_act.md` |
| TL-045 | Employment Act (Chapter 226) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/employments_act.md` |
| TL-046 | Income Tax Act (Chapter 338) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/income_tax_act.md` |
| TL-047 | Patents Act (Chapter 216) (repealed) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/patents_act.md` |
| TL-048 | Penal Code Act (Chapter 120) | ULII / Laws.Africa | Civic & Constitutional | Tier 1 – Authoritative legal text | Authoritative reference | `legislations/penal_code_act.md` |

## Summary by corpus area

| Corpus area | Count |
| ----------- | ----- |
| Civic & Constitutional | 12 |
| **Total** | **12** |

## Notes

- The CSV file is the live metadata register used for corpus management.
- Each legislation file begins with a `[{metadata ...}]` header that mirrors these Doc IDs.
- Sources support factual citation of statutory and constitutional provisions; they do not provide legal advice.
- Earlier education / health / scam processed sources were removed when the corpus was switched to legislations.
