# Corpus Source Register

This register is the project documentation view of the approved corpus metadata. The authoritative source of truth is the CSV file in this folder: [Corpus_Source_Register.csv](Corpus_Source_Register.csv).

## Corpus status

- 37 approved sources recorded in the CSV register
- 27 Tier 1 official primary sources
- 6 Tier 2 fact-check sources
- 3 Tier 2 reputable secondary sources
- 1 authoritative legal text
- Coverage includes education, digital information, public health, national statistics, and scam/fact-check cases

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

| Doc ID | Title                                                                            | Source                           | Area                    | Credibility                       | Role                          |
| ------ | -------------------------------------------------------------------------------- | -------------------------------- | ----------------------- | --------------------------------- | ----------------------------- |
| TL-001 | Schools and Institutions Calendar for Academic Year 2026                         | Ministry of Education and Sports | Education               | Tier 1 – Official primary         | Current evidence              |
| TL-003 | Call for Students’ Loan Applications for Academic Year 2026/27                   | Ministry of Education and Sports | Education               | Tier 1 – Official primary         | Current evidence              |
| TL-007 | Misinformation – FAQs                                                            | Uganda Communications Commission | Digital Information     | Tier 1 – Official primary         | Reference guidance            |
| TL-012 | National Population and Housing Census 2024 – Final Report Volume I              | Uganda Bureau of Statistics      | National Statistics     | Tier 1 – Official primary         | Baseline evidence             |
| TL-021 | Constitution of the Republic of Uganda – Consolidated at 31 Dec 2023             | ULII / Laws.Africa               | Civic & Constitutional  | Tier 1 – Authoritative legal text | Authoritative reference       |
| TL-022 | No, Uganda has not banned TikTok as claimed in viral videos                      | Africa Check                     | Fact Checks             | Tier 2 – Established fact-check   | Refuting evidence             |
| TL-027 | Press Statement – Ebola Bundibugyo Virus Disease Outbreak 2026                   | Ministry of Health               | Public Health           | Tier 1 – Official primary         | Initial event evidence        |
| TL-029 | Uganda Declared Ebola Free – 28 July 2026                                        | Ministry of Health               | Public Health           | Tier 1 – Official primary         | Superseding evidence          |
| TL-034 | Fake News: Police Had Not Yet Issued Polling-Constable Recruitment Communication | Uganda Police Force              | Scams & Public Services | Tier 1 – Official primary         | Initial / superseded evidence |
| TL-037 | Arrest over Alleged Fraudulent Labour Recruitment                                | Uganda Police Force              | Scams & Public Services | Tier 1 – Official primary         | Current scam evidence         |

## Notes

- The CSV file is the live metadata register used for corpus management.
- Local document files should be named consistently with the Doc ID or the title and then mapped back into the CSV.
- Placeholder corpus documents have been removed so the corpus reflects the actual approved sources and not temporary demo-only summaries.
