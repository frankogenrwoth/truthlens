"""Unit tests for the verdict-text composition and aggregation logic.

Pure-function tests: no model, no graph, no store. The categories are
checked against the full truth table because `combine_verdicts` relies on
this being right, and the text is checked because it is what a reader
actually sees.
"""

from __future__ import annotations

import unittest

from src.domain.models import (
    ClaimVerdict,
    EvidenceDocument,
    Investigation,
    Claim,
    InvestigationStatus,
    SourceReference,
    SubClaim,
    Verdict,
    VerdictCategory,
)
from src.domain.verdict_text import (
    NO_ASSESSMENT,
    attach_explanations,
    average_confidence,
    compose_document_summary,
    compose_subclaim_explanation,
    deduplicate_citations,
    deduplicate_evidence,
    overall_category,
)


def _claim(claim_id: str, text: str, span: str | None = None) -> SubClaim:
    return SubClaim(claim_id=claim_id, text=text, source_span=span)


def _claim_verdict(
    claim_id: str,
    text: str,
    category: VerdictCategory,
    *,
    confidence: float | None = 0.8,
    assessment: str = "The evidence agrees with the assertion.",
    span: str | None = None,
    evidence: list[EvidenceDocument] | None = None,
    citations: list[SourceReference] | None = None,
) -> ClaimVerdict:
    return ClaimVerdict(
        sub_claim=_claim(claim_id, text, span),
        verdict=Verdict(
            category=category,
            confidence=confidence,
            explanation="",
            citations=citations or [],
        ),
        assessment=assessment,
        evidence=evidence or [],
    )


# --- the "The text claims ..." explanation -------------------------------


class SubClaimExplanationTest(unittest.TestCase):
    def test_the_explanation_leads_with_the_verbatim_claim(self) -> None:
        cv = _claim_verdict("c1", "Kampala is the capital.", VerdictCategory.SUPPORTED)
        text = compose_subclaim_explanation(cv)
        self.assertTrue(text.startswith('The text claims: "Kampala is the capital."'))

    def test_the_claim_is_never_paraphrased_by_the_model(self) -> None:
        # `assessment` talks about the claim; the anchor quotes it verbatim.
        cv = _claim_verdict(
            "c1",
            "Museveni is over 90.",
            VerdictCategory.REFUTED,
            assessment="The biography says he was born in 1944.",
        )
        text = compose_subclaim_explanation(cv)
        self.assertIn('The text claims: "Museveni is over 90."', text)
        self.assertIn("born in 1944", text)
        self.assertEqual(cv.claim_statement, "Museveni is over 90.")

    def test_every_component_appears(self) -> None:
        cv = _claim_verdict(
            "c1",
            "Trade rose in Q3.",
            VerdictCategory.SUPPORTED,
            confidence=0.91,
            assessment="The quarterly bulletin confirms growth.",
            span="Trade rose in Q3, the bulletin says.",
            evidence=[
                EvidenceDocument(title="Bulletin", source="corpus/b.md", text="up"),
            ],
        )
        text = compose_subclaim_explanation(cv)
        self.assertIn('The text claims: "Trade rose in Q3."', text)
        self.assertIn('Stated in:    "Trade rose in Q3, the bulletin says."', text)
        self.assertIn("1 source — Bulletin", text)
        self.assertIn("The quarterly bulletin confirms growth.", text)
        self.assertIn("SUPPORTED (confidence 0.91)", text)

    def test_the_verdict_stamp_names_the_category_and_confidence(self) -> None:
        cv = _claim_verdict("c1", "X", VerdictCategory.REFUTED, confidence=0.93)
        self.assertIn("REFUTED (confidence 0.93)", compose_subclaim_explanation(cv))

    def test_a_missing_confidence_is_stated_not_hidden(self) -> None:
        cv = _claim_verdict("c1", "X", VerdictCategory.UNVERIFIED, confidence=None)
        self.assertIn("UNVERIFIED (no confidence score)", compose_subclaim_explanation(cv))

    def test_absent_evidence_says_so(self) -> None:
        cv = _claim_verdict("c1", "X", VerdictCategory.UNVERIFIED)
        self.assertIn("Evidence:     none retrieved", compose_subclaim_explanation(cv))

    def test_a_missing_assessment_gets_an_explicit_placeholder(self) -> None:
        cv = _claim_verdict("c1", "X", VerdictCategory.UNVERIFIED, assessment="")
        self.assertIn(NO_ASSESSMENT, compose_subclaim_explanation(cv))

    def test_a_span_equal_to_the_claim_is_not_repeated(self) -> None:
        cv = _claim_verdict("c1", "Same words.", VerdictCategory.SUPPORTED, span="Same words.")
        self.assertNotIn("Stated in:", compose_subclaim_explanation(cv))

    def test_more_than_two_sources_are_summarised_not_listed(self) -> None:
        cv = _claim_verdict(
            "c1",
            "X",
            VerdictCategory.SUPPORTED,
            evidence=[
                EvidenceDocument(title=f"T{i}", source="s", text="t") for i in range(4)
            ],
        )
        text = compose_subclaim_explanation(cv)
        self.assertIn("4 sources", text)
        self.assertIn("(+2 more)", text)

    def test_the_explanation_stays_on_one_line_per_component(self) -> None:
        cv = _claim_verdict(
            "c1",
            "X",
            VerdictCategory.SUPPORTED,
            assessment="A long\nassessment\tthat\nwraps.",
        )
        text = compose_subclaim_explanation(cv)
        self.assertIn("A long assessment that wraps.", text)


# --- attaching explanations back onto the verdicts ----------------------


class AttachExplanationsTest(unittest.TestCase):
    def test_the_composed_text_lands_on_verdict_explanation(self) -> None:
        # This is the whole point: every existing consumer of a `Verdict`
        # shows the full explanation without knowing about sub-claims.
        cv = _claim_verdict("c1", "Kampala is the capital.", VerdictCategory.SUPPORTED)
        attached = attach_explanations([cv])[0]
        self.assertTrue(attached.verdict.explanation.startswith("The text claims:"))
        self.assertIn("SUPPORTED", attached.verdict.explanation)

    def test_the_category_and_confidence_survive_attaching(self) -> None:
        cv = _claim_verdict("c1", "X", VerdictCategory.REFUTED, confidence=0.77)
        attached = attach_explanations([cv])[0]
        self.assertIs(attached.verdict.category, VerdictCategory.REFUTED)
        self.assertEqual(attached.verdict.confidence, 0.77)

    def test_the_originals_are_not_mutated(self) -> None:
        cv = _claim_verdict("c1", "X", VerdictCategory.SUPPORTED)
        attach_explanations([cv])
        self.assertEqual(cv.verdict.explanation, "")


# --- category aggregation ------------------------------------------------


class OverallCategoryTest(unittest.TestCase):
    def _category(self, *categories: VerdictCategory) -> VerdictCategory:
        return overall_category(
            [
                _claim_verdict(f"c{i}", f"claim {i}", category)
                for i, category in enumerate(categories)
            ]
        )

    def test_no_claims_is_unverified(self) -> None:
        self.assertIs(overall_category([]), VerdictCategory.UNVERIFIED)

    def test_all_unverified_is_unverified(self) -> None:
        self.assertIs(
            self._category(VerdictCategory.UNVERIFIED, VerdictCategory.UNVERIFIED),
            VerdictCategory.UNVERIFIED,
        )

    def test_unverified_never_lifts_a_document(self) -> None:
        # Unsettled claims are the floor, not a vote.
        self.assertIs(
            self._category(VerdictCategory.SUPPORTED, VerdictCategory.UNVERIFIED),
            VerdictCategory.SUPPORTED,
        )
        self.assertIs(
            self._category(VerdictCategory.UNVERIFIED, VerdictCategory.UNVERIFIED),
            VerdictCategory.UNVERIFIED,
        )

    def test_all_supported_is_supported(self) -> None:
        self.assertIs(
            self._category(VerdictCategory.SUPPORTED, VerdictCategory.SUPPORTED),
            VerdictCategory.SUPPORTED,
        )

    def test_all_refuted_is_refuted(self) -> None:
        self.assertIs(
            self._category(VerdictCategory.REFUTED, VerdictCategory.REFUTED),
            VerdictCategory.REFUTED,
        )

    def test_all_outdated_is_outdated(self) -> None:
        self.assertIs(
            self._category(VerdictCategory.OUTDATED, VerdictCategory.OUTDATED),
            VerdictCategory.OUTDATED,
        )

    def test_supported_plus_refuted_is_mixed(self) -> None:
        self.assertIs(
            self._category(VerdictCategory.SUPPORTED, VerdictCategory.REFUTED),
            VerdictCategory.MIXED,
        )

    def test_a_single_refutation_makes_the_document_mixed(self) -> None:
        # Majority is not the rule: the text as a whole is not accurate.
        self.assertIs(
            self._category(
                VerdictCategory.SUPPORTED,
                VerdictCategory.SUPPORTED,
                VerdictCategory.REFUTED,
            ),
            VerdictCategory.MIXED,
        )

    def test_mixed_propagates(self) -> None:
        self.assertIs(
            self._category(VerdictCategory.MIXED, VerdictCategory.SUPPORTED),
            VerdictCategory.MIXED,
        )

    def test_outdated_alongside_supported_is_mixed(self) -> None:
        self.assertIs(
            self._category(VerdictCategory.SUPPORTED, VerdictCategory.OUTDATED),
            VerdictCategory.MIXED,
        )


class AverageConfidenceTest(unittest.TestCase):
    def test_no_claims_has_no_confidence(self) -> None:
        self.assertIsNone(average_confidence([]))

    def test_unsettled_claims_are_excluded_not_counted_as_zero(self) -> None:
        claim_verdicts = [
            _claim_verdict("c1", "a", VerdictCategory.SUPPORTED, confidence=0.8),
            _claim_verdict("c2", "b", VerdictCategory.UNVERIFIED, confidence=None),
        ]
        self.assertEqual(average_confidence(claim_verdicts), 0.8)

    def test_it_is_the_mean_over_the_claims_that_scored(self) -> None:
        claim_verdicts = [
            _claim_verdict("c1", "a", VerdictCategory.SUPPORTED, confidence=0.6),
            _claim_verdict("c2", "b", VerdictCategory.SUPPORTED, confidence=0.8),
        ]
        self.assertEqual(average_confidence(claim_verdicts), 0.7)

    def test_all_unscored_has_no_confidence(self) -> None:
        claim_verdicts = [
            _claim_verdict("c1", "a", VerdictCategory.UNVERIFIED, confidence=None),
        ]
        self.assertIsNone(average_confidence(claim_verdicts))


# --- the document summary -----------------------------------------------


class DocumentSummaryTest(unittest.TestCase):
    def test_no_claims_says_the_text_had_none(self) -> None:
        self.assertIn("No testable claims", compose_document_summary(None, []))

    def test_the_lead_line_counts_every_category(self) -> None:
        claim_verdicts = [
            _claim_verdict("c1", "a", VerdictCategory.SUPPORTED, confidence=0.9),
            _claim_verdict("c2", "b", VerdictCategory.REFUTED, confidence=0.7),
            _claim_verdict("c3", "c", VerdictCategory.UNVERIFIED, confidence=None),
        ]
        summary = compose_document_summary(None, claim_verdicts)
        self.assertIn("The text makes 3 testable claims:", summary)
        self.assertIn("1 supported, 1 refuted and 1 unverified", summary)

    def test_a_single_claim_reads_without_a_plural_claim(self) -> None:
        summary = compose_document_summary(
            None, [_claim_verdict("c1", "a", VerdictCategory.SUPPORTED)]
        )
        self.assertIn("The text makes 1 testable claim:", summary)

    def test_the_overall_verdict_is_stated(self) -> None:
        verdict = Verdict(category=VerdictCategory.MIXED, confidence=0.8)
        summary = compose_document_summary(
            verdict,
            [
                _claim_verdict("c1", "a", VerdictCategory.SUPPORTED, confidence=0.9),
                _claim_verdict("c2", "b", VerdictCategory.REFUTED, confidence=0.7),
            ],
        )
        self.assertIn("Overall verdict: MIXED (confidence 0.80)", summary)

    def test_without_a_verdict_the_computed_category_is_still_shown(self) -> None:
        summary = compose_document_summary(
            None, [_claim_verdict("c1", "a", VerdictCategory.REFUTED)]
        )
        self.assertIn("Overall verdict: REFUTED", summary)

    def test_every_claim_gets_a_numbered_row_in_order(self) -> None:
        claim_verdicts = [
            _claim_verdict("c1", "Kampala is the capital.", VerdictCategory.SUPPORTED, confidence=0.88),
            _claim_verdict("c2", "Trade rose in Q3.", VerdictCategory.UNVERIFIED, confidence=None),
        ]
        summary = compose_document_summary(None, claim_verdicts)
        self.assertIn('1. SUPPORTED  (0.88)  "Kampala is the capital."', summary)
        self.assertIn('2. UNVERIFIED (—)     "Trade rose in Q3."', summary)

    def test_the_rows_point_at_the_explanations_rather_than_restating_them(self) -> None:
        claim_verdicts = [
            _claim_verdict(
                "c1",
                "X",
                VerdictCategory.SUPPORTED,
                assessment="A long piece of reasoning that should not be repeated here.",
            )
        ]
        summary = compose_document_summary(None, claim_verdicts)
        self.assertNotIn("long piece of reasoning", summary)
        self.assertIn('"X"', summary)


# --- deduplication -------------------------------------------------------


class DeduplicationTest(unittest.TestCase):
    def test_citations_are_unioned_in_first_seen_order(self) -> None:
        shared = SourceReference(title="Bulletin", url="https://x/1")
        claim_verdicts = [
            _claim_verdict("c1", "a", VerdictCategory.SUPPORTED, citations=[shared]),
            _claim_verdict(
                "c2",
                "b",
                VerdictCategory.SUPPORTED,
                citations=[shared, SourceReference(title="Other", url="https://x/2")],
            ),
        ]
        union = deduplicate_citations(claim_verdicts)
        self.assertEqual([c.url for c in union], ["https://x/1", "https://x/2"])

    def test_a_urlless_citation_is_keyed_on_provenance_and_title(self) -> None:
        claim_verdicts = [
            _claim_verdict(
                "c1",
                "a",
                VerdictCategory.SUPPORTED,
                citations=[
                    SourceReference(title="Penal Code", provenance="corpus/p.md")
                ],
            ),
            _claim_verdict(
                "c2",
                "b",
                VerdictCategory.SUPPORTED,
                citations=[
                    SourceReference(title="Penal Code", provenance="corpus/p.md")
                ],
            ),
        ]
        self.assertEqual(len(deduplicate_citations(claim_verdicts)), 1)

    def test_evidence_is_unioned_and_deduplicated_on_text(self) -> None:
        item = EvidenceDocument(title="Bulletin", source="corpus/b.md", text="growth of 4%")
        claim_verdicts = [
            _claim_verdict("c1", "a", VerdictCategory.SUPPORTED, evidence=[item]),
            _claim_verdict("c2", "b", VerdictCategory.SUPPORTED, evidence=[item]),
        ]
        self.assertEqual(len(deduplicate_evidence(claim_verdicts)), 1)

    def test_distinct_evidence_survives_the_union(self) -> None:
        claim_verdicts = [
            _claim_verdict(
                "c1",
                "a",
                VerdictCategory.SUPPORTED,
                evidence=[
                    EvidenceDocument(title="A", source="s", text="one"),
                    EvidenceDocument(title="B", source="s", text="two"),
                ],
            ),
            _claim_verdict(
                "c2",
                "b",
                VerdictCategory.SUPPORTED,
                evidence=[EvidenceDocument(title="C", source="s", text="three")],
            ),
        ]
        self.assertEqual(len(deduplicate_evidence(claim_verdicts)), 3)

    def test_no_claims_yields_empty_unions(self) -> None:
        self.assertEqual(deduplicate_citations([]), [])
        self.assertEqual(deduplicate_evidence([]), [])


# --- the aggregate holds every field ------------------------------------


class InvestigationCarriesClaimsTest(unittest.TestCase):
    def test_an_investigation_carries_its_text_and_claim_verdicts(self) -> None:
        from datetime import datetime, timezone

        investigation = Investigation(
            id="inv-1",
            claim=Claim(text="a text"),
            status=InvestigationStatus.COMPLETED,
            steps_taken=4,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            sub_claims=[_claim("c1", "x")],
            claim_verdicts=[_claim_verdict("c1", "x", VerdictCategory.SUPPORTED)],
        )
        self.assertEqual(len(investigation.sub_claims), 1)
        self.assertEqual(len(investigation.claim_verdicts), 1)
        self.assertEqual(investigation.claim_verdicts[0].claim_statement, "x")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
