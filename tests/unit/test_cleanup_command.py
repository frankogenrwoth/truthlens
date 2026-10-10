"""Retention job and inactive scheduler examples; temporary databases only."""

from __future__ import annotations

import configparser
import io
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, call, patch

from src.cleanup_investigations import main, run_cleanup
from src.config import ROOT_DIR, Settings
from src.domain.models import Claim, Investigation, InvestigationStatus
from src.infrastructure.investigation_store import SqliteInvestigationStore


NOW = datetime(2026, 10, 10, 12, tzinfo=timezone.utc)
PRIVATE = "PRIVATE_CLAIM_AND_EVIDENCE_DO_NOT_LOG"


class CleanupCommandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "investigations.db"
        self.store = SqliteInvestigationStore(self.path)
        self.store.open()
        logging_patch = patch("src.cleanup_investigations.logging.basicConfig")
        logging_patch.start()
        self.addCleanup(logging_patch.stop)

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def seed(self, record_id: str, created_at: datetime, *, allowed: bool = False) -> Investigation:
        case = Investigation(id=record_id, claim=Claim(PRIVATE),
                             status=InvestigationStatus.COMPLETED, steps_taken=1,
                             created_at=created_at, memory_reuse_allowed=allowed)
        self.store.save(case)
        return case

    def test_existing_cleanup_operation_is_called_once_and_store_is_closed(self) -> None:
        store = Mock()
        store.cleanup_expired.return_value = 3
        with patch("src.cleanup_investigations.SqliteInvestigationStore", return_value=store) as factory:
            with self.assertLogs("src.cleanup_investigations", level="INFO") as logs:
                result = run_cleanup(self.path, now=NOW)
        factory.assert_called_once_with(self.path)
        self.assertEqual(store.method_calls, [call.open(), call.cleanup_expired(now=NOW), call.close()])
        self.assertEqual((result.exit_code, result.deleted_count), (0, 3))
        self.assertEqual(result.started_at.utcoffset(), timedelta(0))
        self.assertEqual(result.completed_at.utcoffset(), timedelta(0))
        self.assertGreaterEqual(result.completed_at, result.started_at)
        output = " ".join(logs.output)
        for field in ("cleanup_started", "cleanup_completed", "started_at=", "completed_at=",
                      "deleted_count=3", "status=success"):
            self.assertIn(field, output)

    def test_settings_database_is_respected_by_main(self) -> None:
        settings = Settings(sqlite_path=str(self.path))
        with patch("src.cleanup_investigations.load_settings", return_value=settings) as loader:
            with patch("src.cleanup_investigations.run_cleanup") as cleanup:
                cleanup.return_value.exit_code = 0
                self.assertEqual(main([]), 0)
        loader.assert_called_once_with()
        cleanup.assert_called_once_with(str(self.path))

    def test_explicit_database_override_does_not_load_unrelated_settings(self) -> None:
        with patch("src.cleanup_investigations.load_settings") as loader:
            with patch("src.cleanup_investigations.run_cleanup") as cleanup:
                cleanup.return_value.exit_code = 1
                self.assertEqual(main(["--database", str(self.path)]), 1)
        loader.assert_not_called()
        cleanup.assert_called_once_with(self.path)

    def test_configuration_error_is_nonzero_and_redacted(self) -> None:
        with patch("src.cleanup_investigations.load_settings", side_effect=ValueError(PRIVATE)):
            with self.assertLogs("src.cleanup_investigations", level="ERROR") as logs:
                self.assertEqual(main([]), 1)
        self.assertNotIn(PRIVATE, str(logs.output))
        self.assertIn("status=failure", str(logs.output))

    def test_invalid_command_arguments_exit_nonzero(self) -> None:
        with patch("sys.stderr", new=io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                main(["--invalid-option"])
        self.assertEqual(error.exception.code, 2)

    def test_relative_database_path_resolves_against_project_root(self) -> None:
        store = Mock()
        store.cleanup_expired.return_value = 0
        with patch("src.cleanup_investigations.ROOT_DIR", Path(self.tmp.name)):
            with patch("src.cleanup_investigations.SqliteInvestigationStore", return_value=store) as factory:
                self.assertEqual(run_cleanup("investigations.db", now=NOW).exit_code, 0)
        factory.assert_called_once_with(self.path)

if __name__ == "__main__":
    unittest.main()
