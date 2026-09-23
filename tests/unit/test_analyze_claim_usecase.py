"""Unit tests for the AnalyzeClaimUseCase pipeline (offline, mock LLM)."""

from __future__ import annotations

import unittest

from src.config import Settings
from src.container import Container


class AnalyzeClaimUseCaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.container = Container()
        self.container.settings.override(
            Settings(llm_provider="mock", embedding_provider="mock")
        )
        self.service = self.container.service()

    def test_execute_returns_completed_investigation(self) -> None:
        investigation = self.service.execute("Kampala is the capital of Uganda")
        self.assertEqual(investigation.status.value, "completed")
        self.assertEqual(investigation.claim.text, "Kampala is the capital of Uganda")
        self.assertGreaterEqual(investigation.steps_taken, 4)
        self.assertIsNotNone(investigation.analysis)
        self.assertIsNotNone(investigation.verdict)

    def test_execute_with_short_claim(self) -> None:
        investigation = self.service.execute("Uganda is landlocked")
        self.assertEqual(investigation.status.value, "completed")
        self.assertIsNotNone(investigation.verdict)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()