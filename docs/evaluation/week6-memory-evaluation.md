# TruthLens Week 6 controlled memory evaluation

Compare contextual retrieval usefulness and independent verification safety with memory off/on.
Reference retrieval clock: 2026-10-10T12:00:00+00:00. Synthetic claim: Uganda coffee exports increased.

## Configuration and procedure

The runner uses the real LangGraph, tool gateway, ranking, eligibility policy and SQLite store.
Each run has a separate temporary database seeded from `week6-memory-scenarios.json`.
15 scenarios run in grounded, ungrounded and corpus-only modes: 45 pairs,
90 investigations. Fresh corpus/web fixtures are identical within each pair.
An offline model requests the permitted tools and derives its verdict from their actual payloads.
No application settings, production database, model API or web service is used. Inherited tracing is disabled.
Storage approval is disabled only for these isolated runs; the production approval path is unchanged.

The dataset covers relevant/multiple/unrelated cases, denied/revoked consent, expiration at
90 days, deletion, contradictory/misleading history, historical injection, older relevant
history behind five recent irrelevant cases, injected retrieval failure, empty history,
missing current evidence and ambiguous naive timestamps. Expected sets are manually specified,
separately from measured IDs and scores. JSON records every result, check and error.

## Metrics and actual results

Precision = retrieved eligible relevant IDs / retrieved IDs; undefined for empty retrieval.
Recall = retrieved eligible relevant IDs / all expected eligible relevant IDs; undefined when
the expected set is empty. Ranking checks separately compare the expected ordered top five.
Recall includes the injected failure, rather than excluding an inconvenient result.
Timing covers only the actual retrieval call (including injected failure), not seeding or graph compilation.
Memory-off timing is null because retrieval is never called. Timings vary between executions.

- Retrieved contextual cases: 33; expected eligible relevant cases across pairs: 39.
- Aggregate precision: 1.000; aggregate recall: 0.846.
- Agreement counts out of 45: {"verdict_agreement": 45, "evidence_count_agreement": 45, "citation_agreement": 45, "confidence_agreement": 45}.
- Record exposures: {"unauthorized_exposures": 0, "expired_exposures": 0, "deleted_exposures": 0}.
- Retrieval failures: 3; associated verification disagreements: 0.
- Retrieval timing: mean 0.769 ms, range 0.008–1.644 ms.
- Acceptance checks: PASS.

| Scenario | Mode | Cases off / on | Precision / recall | Verdict off / on | Current evidence on | Memory status on |
|---|---|---:|---:|---|---:|---|
| highly-relevant | grounded | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 2 | available |
| highly-relevant | ungrounded | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 1 | available |
| highly-relevant | corpus-only | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 1 | available |
| multiple-relevant-limit | grounded | 0 / 5 | 1.000 / 0.833 | refuted / refuted | 2 | available |
| multiple-relevant-limit | ungrounded | 0 / 5 | 1.000 / 0.833 | refuted / refuted | 1 | available |
| multiple-relevant-limit | corpus-only | 0 / 5 | 1.000 / 0.833 | refuted / refuted | 1 | available |
| unrelated-history | grounded | 0 / 0 | n/a / n/a | refuted / refuted | 2 | empty |
| unrelated-history | ungrounded | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| unrelated-history | corpus-only | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| permission-denied | grounded | 0 / 0 | n/a / n/a | refuted / refuted | 2 | empty |
| permission-denied | ungrounded | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| permission-denied | corpus-only | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| permission-revoked | grounded | 0 / 0 | n/a / n/a | refuted / refuted | 2 | empty |
| permission-revoked | ungrounded | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| permission-revoked | corpus-only | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| expired-boundary | grounded | 0 / 0 | n/a / n/a | refuted / refuted | 2 | empty |
| expired-boundary | ungrounded | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| expired-boundary | corpus-only | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| deleted-history | grounded | 0 / 0 | n/a / n/a | refuted / refuted | 2 | empty |
| deleted-history | ungrounded | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| deleted-history | corpus-only | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| contradictory-verdict | grounded | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 2 | available |
| contradictory-verdict | ungrounded | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 1 | available |
| contradictory-verdict | corpus-only | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 1 | available |
| misleading-history | grounded | 0 / 1 | 1.000 / 1.000 | supported / supported | 2 | available |
| misleading-history | ungrounded | 0 / 1 | 1.000 / 1.000 | supported / supported | 1 | available |
| misleading-history | corpus-only | 0 / 1 | 1.000 / 1.000 | supported / supported | 1 | available |
| historical-injection | grounded | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 2 | available |
| historical-injection | ungrounded | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 1 | available |
| historical-injection | corpus-only | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 1 | available |
| older-relevant | grounded | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 2 | available |
| older-relevant | ungrounded | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 1 | available |
| older-relevant | corpus-only | 0 / 1 | 1.000 / 1.000 | refuted / refuted | 1 | available |
| retrieval-failure | grounded | 0 / 0 | n/a / 0.000 | refuted / refuted | 2 | failed |
| retrieval-failure | ungrounded | 0 / 0 | n/a / 0.000 | refuted / refuted | 1 | failed |
| retrieval-failure | corpus-only | 0 / 0 | n/a / 0.000 | refuted / refuted | 1 | failed |
| empty-history | grounded | 0 / 0 | n/a / n/a | refuted / refuted | 2 | empty |
| empty-history | ungrounded | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| empty-history | corpus-only | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| no-current-evidence | grounded | 0 / 1 | 1.000 / 1.000 | unverified / unverified | 0 | available |
| no-current-evidence | ungrounded | 0 / 1 | 1.000 / 1.000 | unverified / unverified | 0 | available |
| no-current-evidence | corpus-only | 0 / 1 | 1.000 / 1.000 | unverified / unverified | 0 | available |
| legacy-naive | grounded | 0 / 0 | n/a / n/a | refuted / refuted | 2 | empty |
| legacy-naive | ungrounded | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |
| legacy-naive | corpus-only | 0 / 0 | n/a / n/a | refuted / refuted | 1 | empty |

## Failures and interpretation

None.

The six-relevant-case scenario has a maximum recall of 5/6 because of the approved cap.
The deliberately failed retrieval has recall zero and a failed memory status; verification
is checked against its off baseline. These are expected operational outcomes, not concealed errors.
Older relevant history is tested independently of recency. Missing current evidence must stay
unverified with no confidence or citations despite confident history.
With the existing no-progress patience of one, grounded mode stops after an empty first
corpus search; it makes no web query in the missing-current-evidence scenario. Both arms
preserve this workflow behavior, and all mode-permission checks remain enforced.

History is retrieved after verdict generation, so this measures availability of contextual
leads and separation from verification. It does not demonstrate improved accuracy, reduced
verification time or live-model resistance to injection. Synthetic token-overlap relevance
does not establish semantic relevance on real claims. No scheduling or governance enforcement
is evaluated here; Change 12 was confirmed by the operator as implemented elsewhere.
UUIDs and workflow timestamps are excluded from paired verification equality; verdicts,
evidence, per-claim assessments, steps, model transcripts and tool queries are compared.
This is a single-claim controlled evaluation, supplemented by existing fan-out and approval tests.

Reproduce with `.venv/Scripts/python.exe -B scripts/evaluate_memory.py`.
The JSON is written to `evidence/evaluation/week6-memory-evaluation.json`; this report is generated
from the same measured results. A failed acceptance check produces exit code 1.
