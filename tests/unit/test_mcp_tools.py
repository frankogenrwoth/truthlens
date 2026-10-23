"""Unit tests for the MCP toolset — the capabilities behind the interface.

These tests exercise the toolset directly rather than through the MCP
server, because what they check is the *policy* the surface claims:
which modes a client may ask for, what happens to text that is too long
or empty, that a run is never persisted, and that retrieved content is
handed over as data rather than as instructions.

The protocol-level behaviour (how a bad request is reported to a
client) is covered by `test_mcp_failures.py`; the end-to-end path
through a real stdio server is covered by `test_mcp_roundtrip.py`.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from src.adapters.mcp.schemas import (
    MCP_MAX_INPUT_CHARS,
    MCP_MAX_LIST_LIMIT,
    MCP_MAX_TOP_K,
    SourceSummary,
)
from src.adapters.mcp.tools import (
    McpToolError,
    McpToolset,
    parse_allowed_modes,
)
from src.domain.models import (
    Claim,
    ClaimVerdict,
    EvidenceDocument,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    SourceReference,
    SubClaim,
    Verdict,
    VerdictCategory,
)


def _investigation(
    *,
    identifier: str = "inv-1",
    mode: RetrievalMode = RetrievalMode.CORPUS_ONLY,
) -> Investigation:
    """A completed investigation with one sub-claim and one citation."""
    now = datetime(2026, 10, 9, 12, 0, tzinfo=timezone.utc)
    citation = SourceReference(
        title="Constitution of the Republic of Uganda",
        url="https://ulii.org/en/akn/ug/act/statute/1995/constitution/eng@2023-12-31",
        source_type="corpus",
        provenance="corpus",
        metadata={"source_id": "TL-021", "source_org": "ULII / Laws.Africa"},
    )
    verdict = Verdict(
        category=VerdictCategory.SUPPORTED,
        confidence=0.91,
        explanation="The text claims: X. Supported (0.91).",
        citations=[citation],
    )
    evidence = EvidenceDocument(
        title="Constitution of the Republic of Uganda",
        source="ULII / Laws.Africa",
        url="https://ulii.org/en/akn/ug/act/statute/1995/constitution/eng@2023-12-31",
        text="Article 105. A person elected President shall hold office for a term of five years.",
        score=0.88,
        metadata={"source_id": "TL-021"},
    )
    sub_claim = SubClaim(claim_id="c1", text="The presidential term is five years.")
    return Investigation(
        id=identifier,
        claim=Claim(text="The presidential term is five years."),
        status=InvestigationStatus.COMPLETED,
        steps_taken=3,
        created_at=now,
        completed_at=now,
        mode=mode,
        verdict=verdict,
        evidence=[evidence],
        sub_claims=[sub_claim],
        claim_verdicts=[
            ClaimVerdict(
                sub_claim=sub_claim,
                verdict=verdict,
                assessment="Article 105 states the five-year term.",
                evidence=[evidence],
                iterations=2,
                stop_reason="final_answer",
            )
        ],
    )


class _RecordingWorkflow:
    """A workflow that records how it was called and returns a fixed run."""

    def __init__(self, investigation: Investigation | None = None) -> None:
        self.investigation = investigation or _investigation()
        self.calls: list[tuple[str, RetrievalMode]] = []

    def run(self, claim: str, *, mode: RetrievalMode = RetrievalMode.GROUNDED) -> Investigation:
        self.calls.append((claim, mode))
        return self.investigation


class _FailingWorkflow:
    def run(self, claim: str, *, mode: RetrievalMode = RetrievalMode.GROUNDED) -> Investigation:
        raise RuntimeError("the model provider is unreachable")


class _FakeCorpus:
    def __init__(self, hits: list[dict] | None = None) -> None:
        self.hits = hits if hits is not None else []
        self.queries: list[tuple[str, int]] = []

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        self.queries.append((query, top_k))
        return self.hits[:top_k]


class _FakeStore:
    """An in-memory investigation store."""

    def __init__(self, investigations: list[ Investigation] | None = None) -> None:
        self.investigations = {item.id: item for item in investigations or []}
        self.get_error: Exception | None = None
        self.list_error: Exception | None = None
        self.writes: list[str] = []

    def get(self, record_id: str) -> Investigation | None:
        if self.get_error is not None:
            raise self.get_error
        return self.investigations.get(record_id)

    def list(self, *, limit: int = 50) -> list[Investigation]:
        if self.list_error is not None:
            raise self.list_error
        return list(self.investigations.values())[:limit]

    def save(self, investigation: Investigation) -> str:
        self.writes.append(investigation.id)
        self.investigations[investigation.id] = investigation
        return investigation.id


class McpToolsetContractTests(unittest.TestCase):
    """The policy the MCP surface claims about itself."""

    def setUp(self) -> None:
        self.workflow = _RecordingWorkflow()
        self.corpus = _FakeCorpus()
        self.store = _FakeStore()
        self.toolset = McpToolset(
            workflow=self.workflow,
            corpus=self.corpus,
            store=self.store,
            allowed_modes=(RetrievalMode.CORPUS_ONLY,),
        )

    # --- verify_claim ------------------------------------------------------

    def test_verify_claim_returns_the_verdict_with_its_evidence(self) -> None:
        result = self.toolset.verify_claim(text="The presidential term is five years.")

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.mode, "corpus-only")
        self.assertEqual(result.document_verdict.category, "supported")
        self.assertEqual(result.document_verdict.confidence, 0.91)
        self.assertEqual(len(result.claims), 1)
        self.assertEqual(result.claims[0].claim, "The presidential term is five years.")
        self.assertEqual(result.claims[0].stop_reason, "final_answer")
        self.assertEqual(result.claims[0].citations[0].metadata["source_id"], "TL-021")
        self.assertEqual(len(result.evidence), 1)

    def test_verify_claim_never_persists(self) -> None:
        result = self.toolset.verify_claim(text="The presidential term is five years.")

        self.assertFalse(result.persisted)
        self.assertEqual(self.store.writes, [])
        self.assertTrue(
            any("not persisted" in note for note in result.notes),
            result.notes,
        )

    def test_persisted_is_measured_not_assumed(self) -> None:
        """A run that is already in the store is reported as persisted."""
        self.store.investigations["inv-1"] = _investigation()

        result = self.toolset.verify_claim(text="The presidential term is five years.")

        self.assertTrue(result.persisted)

    def test_verify_claim_passes_the_requested_mode_to_the_workflow(self) -> None:
        self.toolset.verify_claim(text="A claim.", mode="corpus-only")

        self.assertEqual(self.workflow.calls, [("A claim.", RetrievalMode.CORPUS_ONLY)])

    def test_verify_claim_refuses_a_mode_outside_the_allow_list(self) -> None:
        with self.assertRaises(McpToolError) as caught:
            self.toolset.verify_claim(text="A claim.", mode="grounded")

        message = str(caught.exception)
        self.assertIn("grounded", message)
        self.assertIn("corpus-only", message)
        self.assertEqual(self.workflow.calls, [])

    def test_verify_claim_refuses_an_unknown_mode(self) -> None:
        with self.assertRaises(McpToolError) as caught:
            self.toolset.verify_claim(text="A claim.", mode="telepathy")

        self.assertIn("telepathy", str(caught.exception))
        self.assertIn("grounded", str(caught.exception))

    def test_verify_claim_rejects_empty_text(self) -> None:
        with self.assertRaises(McpToolError):
            self.toolset.verify_claim(text="   ")

    def test_verify_claim_rejects_text_over_the_cap(self) -> None:
        with self.assertRaises(McpToolError) as caught:
            self.toolset.verify_claim(text="x" * (MCP_MAX_INPUT_CHARS + 1))

        self.assertIn(str(MCP_MAX_INPUT_CHARS), str(caught.exception))

    def test_a_configured_cap_can_only_narrow_the_ceiling(self) -> None:
        toolset = McpToolset(
            workflow=self.workflow,
            allowed_modes=(RetrievalMode.CORPUS_ONLY,),
            max_input_chars=10,
        )
        with self.assertRaises(McpToolError) as caught:
            toolset.verify_claim(text="x" * 11)
        self.assertIn("at most 10 characters", str(caught.exception))

        # A configured cap above the hard ceiling is clamped, not honoured.
        generous = McpToolset(
            workflow=self.workflow,
            allowed_modes=(RetrievalMode.CORPUS_ONLY,),
            max_input_chars=MCP_MAX_INPUT_CHARS * 10,
        )
        with self.assertRaises(McpToolError) as caught:
            generous.verify_claim(text="x" * (MCP_MAX_INPUT_CHARS + 1))
        self.assertIn(str(MCP_MAX_INPUT_CHARS), str(caught.exception))

    # --- search_corpus -----------------------------------------------------

    def test_search_corpus_returns_ranked_excerpts(self) -> None:
        self.corpus.hits = [
            {
                "title": "Constitution of the Republic of Uganda",
                "source": "ULII / Laws.Africa",
                "url": "https://ulii.org/en/akn/ug/act/statute/1995/constitution",
                "text": "Article 105. A person elected President shall hold office for five years.",
                "score": 0.88,
                "metadata": {"source_id": "TL-021"},
            }
        ]

        result = self.toolset.search_corpus(query="presidential term", top_k=3)

        self.assertEqual(self.corpus.queries, [("presidential term", 3)])
        self.assertEqual(len(result.hits), 1)
        self.assertEqual(result.hits[0].metadata["source_id"], "TL-021")
        self.assertIn("Article 105", result.hits[0].snippet)

    def test_retrieved_content_is_marked_untrusted(self) -> None:
        self.corpus.hits = [
            {"title": "t", "source": "s", "text": "x", "score": 0.5, "metadata": {}}
        ]

        result = self.toolset.search_corpus(query="q")

        self.assertTrue(result.hits[0].untrusted)

    def test_search_corpus_notes_an_empty_result(self) -> None:
        result = self.toolset.search_corpus(query="nothing matches this")

        self.assertEqual(result.hits, [])
        self.assertIn("not be indexed", result.note)

    def test_search_corpus_rejects_an_empty_query(self) -> None:
        with self.assertRaises(McpToolError):
            self.toolset.search_corpus(query="  ")

    def test_search_corpus_caps_top_k(self) -> None:
        with self.assertRaises(McpToolError) as caught:
            self.toolset.search_corpus(query="q", top_k=MCP_MAX_TOP_K + 1)

        self.assertIn(str(MCP_MAX_TOP_K), str(caught.exception))

    # --- stored investigations ---------------------------------------------

    def test_get_investigation_reads_the_store(self) -> None:
        self.store.investigations["inv-1"] = _investigation()

        result = self.toolset.get_investigation(investigation_id="inv-1")

        self.assertEqual(result.investigation_id, "inv-1")
        self.assertTrue(result.persisted)
        self.assertEqual(result.document_verdict.category, "supported")

    def test_get_investigation_reports_an_unknown_id(self) -> None:
        with self.assertRaises(McpToolError) as caught:
            self.toolset.get_investigation(investigation_id="missing")

        self.assertIn("missing", str(caught.exception))

    def test_list_investigations_honours_the_limit(self) -> None:
        for index in range(5):
            self.store.investigations[f"inv-{index}"] = _investigation(
                identifier=f"inv-{index}"
            )

        result = self.toolset.list_investigations(limit=2)

        self.assertEqual(len(result.investigations), 2)

    def test_list_investigations_notes_an_empty_store(self) -> None:
        result = self.toolset.list_investigations()

        self.assertEqual(result.investigations, [])
        self.assertIn("no investigations", result.note)

    def test_a_missing_store_is_reported_not_raised(self) -> None:
        toolset = McpToolset(workflow=self.workflow, corpus=self.corpus)

        self.assertEqual(toolset.list_investigations().investigations, [])
        with self.assertRaises(McpToolError):
            toolset.get_investigation(investigation_id="inv-1")

    # --- the source register ----------------------------------------------

    def test_corpus_sources_are_exposed_verbatim(self) -> None:
        source = SourceSummary(source_id="TL-021", title="Constitution", source_org="ULII")
        toolset = McpToolset(workflow=self.workflow, source_register=[source])

        self.assertEqual(toolset.corpus_sources(), [source])

    # --- failure propagation ----------------------------------------------

    def test_a_failing_workflow_surfaces_its_error(self) -> None:
        toolset = McpToolset(workflow=_FailingWorkflow())

        with self.assertRaises(RuntimeError):
            toolset.verify_claim(text="A claim.")


class AllowedModeParsingTests(unittest.TestCase):
    """`MCP_ALLOWED_MODES` is a policy, so a typo in it must not be silent."""

    def test_names_are_parsed_into_modes(self) -> None:
        modes = parse_allowed_modes(["corpus-only", "grounded"])

        self.assertEqual(modes, (RetrievalMode.CORPUS_ONLY, RetrievalMode.GROUNDED))

    def test_names_are_trimmed_and_lowercased(self) -> None:
        self.assertEqual(
            parse_allowed_modes(["  Corpus-Only "]), (RetrievalMode.CORPUS_ONLY,)
        )

    def test_duplicates_are_collapsed(self) -> None:
        self.assertEqual(
            parse_allowed_modes(["corpus-only", "corpus-only"]),
            (RetrievalMode.CORPUS_ONLY,),
        )

    def test_an_unknown_name_is_an_error(self) -> None:
        with self.assertRaises(ValueError) as caught:
            parse_allowed_modes(["corpus-only", "telepathy"])

        self.assertIn("telepathy", str(caught.exception))

    def test_an_empty_list_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            parse_allowed_modes([])


class ToolsetLimitTests(unittest.TestCase):
    """The toolset clamps its own limits, whatever the operator asked for."""

    def test_top_k_is_capped_at_the_hard_ceiling(self) -> None:
        toolset = McpToolset(
            workflow=_RecordingWorkflow(),
            max_top_k=MCP_MAX_TOP_K * 5,
        )
        with self.assertRaises(McpToolError) as caught:
            toolset.search_corpus(query="q", top_k=MCP_MAX_TOP_K + 1)

        self.assertIn(str(MCP_MAX_TOP_K), str(caught.exception))

    def test_the_listing_limit_is_capped_at_the_hard_ceiling(self) -> None:
        toolset = McpToolset(
            workflow=_RecordingWorkflow(),
            max_list_limit=MCP_MAX_LIST_LIMIT * 5,
        )
        with self.assertRaises(McpToolError) as caught:
            toolset.list_investigations(limit=MCP_MAX_LIST_LIMIT + 1)

        self.assertIn(str(MCP_MAX_LIST_LIMIT), str(caught.exception))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
