"""Composition of the human-readable verdict text.

A run's output has two levels, and both have to be readable prose rather
than a category enum:

- per sub-claim — "The text claims: X. ... REFUTED (0.91)"
- per document — "The text makes 4 testable claims: 1 refuted, ..."

Only the *middle* clause of a sub-claim explanation comes from the model
(`ClaimVerdict.assessment`, which discusses how the evidence bears on the
claim). The opening clause restates the assertion and the closing stamp
states the category are generated here, so:

- the claim is always quoted verbatim from `SubClaim.text` and can never be
  paraphrased or dropped by a drifting model;
- every sub-claim explanation has the same shape, which is what makes a
  run auditable claim by claim;
- the whole thing is pure logic, so it is unit-testable without a model.

These functions live in `domain` rather than in a node because the CLI
renderer, the API mapper, and the pipeline itself all need the same text
and must not each invent their own phrasing.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Iterable, Sequence

from src.domain.models import (
    ClaimVerdict,
    EvidenceDocument,
    SourceReference,
    Verdict,
    VerdictCategory,
)

#: Placeholder used wherever a component carries no text of its own.
NO_ASSESSMENT = "No assessment was produced for this claim."


def compose_subclaim_explanation(claim_verdict: ClaimVerdict) -> str:
    """Return the full "The text claims ..." explanation for one sub-claim.

    Laid out as fixed lines rather than a flowing sentence so a reader (or
    a diff) can find the claim, its evidence, the model's reading, and the
    resulting category without parsing prose.
    """
    sub_claim = claim_verdict.sub_claim
    verdict = claim_verdict.verdict

    lines = [f'The text claims: "{sub_claim.text}"']
    if sub_claim.source_span and sub_claim.source_span.strip() != sub_claim.text.strip():
        lines.append(f'  Stated in:    "{_one_line(sub_claim.source_span)}"')
    lines.append(f"  Evidence:     {_evidence_line(claim_verdict.evidence)}")
    lines.append(
        f"  Assessment:   {_one_line(claim_verdict.assessment.strip() or NO_ASSESSMENT)}"
    )
    lines.append(f"  Verdict:      {_verdict_stamp(verdict)}")
    return "\n".join(lines)


def compose_document_summary(
    verdict: Verdict | None,
    claim_verdicts: Sequence[ClaimVerdict],
    *,
    lead: str = "",
) -> str:
    """Return the run-level summary that walks every sub-claim verdict.

    `lead` is the model's one-sentence characterisation of the text as a
    whole, placed above the generated body when supplied. The aggregation,
    the overall stamp and every numbered row are generated here, so the
    model is never asked to reproduce the breakdown — and if it cannot be
    reached, the summary still stands on its own.
    """
    total = len(claim_verdicts)
    if total == 0:
        return lead or "No testable claims were found in the submitted text."

    counts = _category_counts(claim_verdicts)
    overall = _overall_category(claim_verdicts)

    lines = [lead] if lead else []
    lines.append(
        "The text makes "
        f"{total} testable claim{'s' if total != 1 else ''}: "
        f"{_count_phrase(counts)}."
    )
    lines.append(
        f"Overall verdict: {_verdict_stamp(verdict) if verdict else overall.value.upper()}"
    )
    lines.append("")
    for index, claim_verdict in enumerate(claim_verdicts, start=1):
        lines.append(f"  {index}. {_row(claim_verdict)}")
    return "\n".join(lines)


def attach_explanations(
    claim_verdicts: Iterable[ClaimVerdict],
) -> list[ClaimVerdict]:
    """Return copies of `claim_verdicts` with composed explanations.

    The composed text is written onto `verdict.explanation` so every
    existing consumer of a `Verdict` — the CLI renderer, the stored
    `verdict_json`, the API response — shows the full explanation without
    knowing anything about sub-claims.
    """
    composed: list[ClaimVerdict] = []
    for claim_verdict in claim_verdicts:
        explanation = compose_subclaim_explanation(claim_verdict)
        composed.append(
            replace(
                claim_verdict,
                verdict=replace(claim_verdict.verdict, explanation=explanation),
            )
        )
    return composed


def deduplicate_citations(
    claim_verdicts: Sequence[ClaimVerdict],
) -> list[SourceReference]:
    """Union the citations across sub-claims, preserving first-seen order.

    Document-level evidence is not merged (each claim keeps its own), but
    the citations are deduplicated here so a reader of the overall verdict
    still sees every source that contributed to it.
    """
    seen: set[str] = set()
    union: list[SourceReference] = []
    for claim_verdict in claim_verdicts:
        for citation in claim_verdict.verdict.citations:
            key = citation.url or f"{citation.provenance}|{citation.title}"
            if key in seen:
                continue
            seen.add(key)
            union.append(citation)
    return union


def deduplicate_evidence(
    claim_verdicts: Sequence[ClaimVerdict],
) -> list[EvidenceDocument]:
    """Union the evidence across sub-claims, deduplicated on text.

    `Investigation.evidence` is a convenience view; the authoritative
    evidence for a claim is the list on its own `ClaimVerdict`.
    """
    seen: set[str] = set()
    union: list[EvidenceDocument] = []
    for claim_verdict in claim_verdicts:
        for item in claim_verdict.evidence:
            key = f"{item.source}|{_one_line(item.text)[:200]}"
            if key in seen:
                continue
            seen.add(key)
            union.append(item)
    return union


def overall_category(claim_verdicts: Sequence[ClaimVerdict]) -> VerdictCategory:
    """The deterministic document-level category for `claim_verdicts`.

    `unverified` is the floor: a claim nobody could settle never makes a
    document look settled. Past that, the category reports *disagreement*
    rather than majority — a document where one claim is refuted is
    `mixed`, not `supported`, because the text as a whole is not accurate.
    """
    return _overall_category(claim_verdicts)


def average_confidence(claim_verdicts: Sequence[ClaimVerdict]) -> float | None:
    """Mean confidence over the claims that reached one, else ``None``.

    Unsettled claims are excluded rather than counted as zero: "we could
    not tell" is missing information, not low confidence.
    """
    scores = [
        claim_verdict.verdict.confidence
        for claim_verdict in claim_verdicts
        if claim_verdict.verdict.confidence is not None
    ]
    if not scores:
        return None
    return round(sum(scores) / len(scores), 4)


# --- internals -----------------------------------------------------------


def _overall_category(claim_verdicts: Sequence[ClaimVerdict]) -> VerdictCategory:
    decided = [
        claim_verdict.verdict.category
        for claim_verdict in claim_verdicts
        if claim_verdict.verdict.category is not VerdictCategory.UNVERIFIED
    ]
    if not decided:
        return VerdictCategory.UNVERIFIED
    distinct = set(decided)
    if VerdictCategory.MIXED in distinct:
        return VerdictCategory.MIXED
    if distinct == {VerdictCategory.SUPPORTED}:
        return VerdictCategory.SUPPORTED
    if distinct == {VerdictCategory.REFUTED}:
        return VerdictCategory.REFUTED
    if distinct == {VerdictCategory.OUTDATED}:
        return VerdictCategory.OUTDATED
    # Anything else is genuine disagreement (supported + refuted, or a
    # stale claim alongside a current one): the text is not uniformly
    # right, and "mixed" says that without implying an outright refutation.
    return VerdictCategory.MIXED


def _category_counts(claim_verdicts: Sequence[ClaimVerdict]) -> dict[VerdictCategory, int]:
    counts = {category: 0 for category in VerdictCategory}
    for claim_verdict in claim_verdicts:
        counts[claim_verdict.verdict.category] += 1
    return counts


def _count_phrase(counts: dict[VerdictCategory, int]) -> str:
    parts = [
        f"{counts[category]} {category.value}"
        for category in VerdictCategory
        if counts[category]
    ]
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + f" and {parts[-1]}"


def _verdict_stamp(verdict: Verdict) -> str:
    if verdict.confidence is None:
        return f"{verdict.category.value.upper()} (no confidence score)"
    return f"{verdict.category.value.upper()} (confidence {verdict.confidence:.2f})"


def _row(claim_verdict: ClaimVerdict) -> str:
    category = claim_verdict.verdict.category.value.upper()
    confidence = (
        f"({claim_verdict.verdict.confidence:.2f})"
        if claim_verdict.verdict.confidence is not None
        else "(—)"
    )
    return f'{category:<10} {confidence:<7} "{claim_verdict.sub_claim.text}"'


def _evidence_line(evidence: Sequence[EvidenceDocument]) -> str:
    if not evidence:
        return "none retrieved"
    total = len(evidence)
    shown = ", ".join(
        f"{_one_line(item.title) or item.source}"
        for item in evidence[:2]
        if _one_line(item.title) or item.source
    )
    remainder = f" (+{total - 2} more)" if total > 2 else ""
    return f"{total} source{'s' if total != 1 else ''} — {shown}{remainder}"


def _one_line(text: str) -> str:
    """Collapse whitespace so a value fits on one rendered line."""
    return " ".join(str(text).split())
