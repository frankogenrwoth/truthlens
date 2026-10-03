"""Unit tests for the agent-loop budget and its settings wiring."""

from __future__ import annotations

import dataclasses
import unittest

from src.config import AgentBudget, load_settings


class BudgetFromSettingsTest(unittest.TestCase):
    def test_it_mirrors_the_configured_values(self) -> None:
        budget = AgentBudget.from_settings(load_settings(env_file="/nonexistent"))
        self.assertEqual(budget.max_iterations, 5)
        self.assertEqual(budget.max_tool_calls, 8)
        self.assertEqual(budget.max_claims_per_text, 6)
        self.assertTrue(budget.critic_enabled)

    def test_settings_without_a_key_fall_back_to_the_defaults(self) -> None:
        budget = AgentBudget.from_settings(load_settings(env_file="/nonexistent"))
        self.assertEqual(budget.evidence_threshold, 0.7)
        self.assertEqual(budget.no_progress_patience, 1)

    def test_every_budget_is_at_least_one(self) -> None:
        # A zero budget would end every claim before it could search, which
        # is never what an operator setting of 0 means.
        base = load_settings(env_file="/nonexistent")
        zeroed = {
            "max_iterations": 0,
            "max_tool_calls": 0,
            "max_corpus_queries": 0,
            "max_search_queries": 0,
            "no_progress_patience": 0,
            "max_claims_per_text": 0,
            "max_input_chars": 0,
            "graph_recursion_limit": 0,
        }
        built = AgentBudget.from_settings(dataclasses.replace(base, **zeroed))
        for name, value in vars(built).items():
            if isinstance(value, int):
                self.assertGreaterEqual(value, 1, f"{name} must be at least 1")


class AllowedToolsDefaultTest(unittest.TestCase):
    def test_the_default_catalogue_uses_the_real_tool_names(self) -> None:
        # The old default named tools that no longer exist, which would have
        # silently emptied the catalogue once the list became live.
        settings = load_settings(env_file="/nonexistent")
        self.assertEqual(
            sorted(settings.allowed_tools),
            ["critic", "query_corpus", "query_web"],
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
