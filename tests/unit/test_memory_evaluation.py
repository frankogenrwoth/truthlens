"""Evaluation validity, reproducibility and honest failure reporting; offline only."""

from copy import deepcopy
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from scripts.evaluate_memory import DATASET, evaluate, main, render_report


class MemoryEvaluationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dataset = json.loads(DATASET.read_text(encoding="utf-8"))
        # Any accidental live connection fails the acceptance checks.
        with patch.object(socket.socket, "connect", side_effect=AssertionError("Network forbidden")):
            cls.result = evaluate(cls.dataset)

    def test_all_scenarios_and_modes_meet_acceptance_criteria(self) -> None:
        self.assertTrue(self.result["passed"], self.result["failures"])
        self.assertEqual(len(self.result["pairs"]), 45)
        self.assertEqual({p["mode"] for p in self.result["pairs"]},
                         {"grounded", "ungrounded", "corpus-only"})

    def test_capped_recall_and_injected_failure_are_reported_honestly(self) -> None:
        for pair in self.result["pairs"]:
            if pair["scenario"] == "multiple-relevant-limit":
                self.assertEqual(pair["precision"], 1)
                self.assertEqual(pair["recall"], 5 / 6)
                self.assertEqual(pair["on"]["scores"], [4] * 5)
            if pair["scenario"] == "retrieval-failure":
                self.assertEqual(pair["recall"], 0)
                self.assertEqual(pair["on"]["memory_status"], "failed")
                self.assertEqual(len(pair["on"]["retrieval_errors"]), 1)
                self.assertTrue(pair["checks"]["full_verification_agreement"])
            self.assertIsNone(pair["off"]["retrieval_ms"])
            self.assertGreaterEqual(pair["on"]["retrieval_ms"], 0)

    def test_repeated_execution_preserves_measured_results_except_timing(self) -> None:
        subset = deepcopy(self.dataset)
        subset["scenarios"] = [s for s in subset["scenarios"]
                               if s["id"] in {"historical-injection", "retrieval-failure"}]
        with patch.object(socket.socket, "connect", side_effect=AssertionError("Network forbidden")):
            repeat = evaluate(subset)
        original = deepcopy(self.result)
        original["pairs"] = [p for p in original["pairs"]
                             if p["scenario"] in {"historical-injection", "retrieval-failure"}]
        for result in (original, repeat):
            for pair in result["pairs"]:
                pair["on"].pop("retrieval_ms")
        self.assertEqual(original, repeat)

    def test_wrong_expectations_fail_cli_and_remain_in_written_reports(self) -> None:
        dataset = deepcopy(self.dataset)
        dataset["scenarios"] = [dataset["scenarios"][0]]
        dataset["scenarios"][0]["expected_ranked_ids"] = ["incorrect-expected-id"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset_path, json_path, report_path = root / "dataset.json", root / "result.json", root / "report.md"
            dataset_path.write_text(json.dumps(dataset), encoding="utf-8")
            with patch.object(socket.socket, "connect", side_effect=AssertionError("Network forbidden")):
                exit_code = main(["--dataset", str(dataset_path), "--json-output", str(json_path),
                                  "--report-output", str(report_path)])
            result = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(exit_code, 1)
            self.assertFalse(result["passed"])
            self.assertEqual(len(result["failures"]), 3)
            self.assertTrue(all(f["check"] == "ranked_ids_match" for f in result["failures"]))
            self.assertIn("Acceptance checks: FAIL", report_path.read_text(encoding="utf-8"))

    def test_report_uses_measured_comparisons_and_discloses_limits(self) -> None:
        report = render_report(self.result)
        self.assertIn("90 investigations", report)
        self.assertIn("maximum recall of 5/6", report)
        self.assertIn("does not demonstrate improved accuracy", report)
        self.assertIn("retrieval-failure", report)
        self.assertIn("Acceptance checks: PASS", report)


if __name__ == "__main__":
    unittest.main()
