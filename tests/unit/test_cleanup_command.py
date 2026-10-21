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

    def test_only_provably_expired_rows_deleted_and_permissions_preserved(self) -> None:
        self.seed("old", NOW - timedelta(days=91))
        self.seed("exact", NOW - timedelta(days=90), allowed=True)
        recent = self.seed("recent", NOW - timedelta(days=90) + timedelta(seconds=1), allowed=True)
        naive = self.seed("legacy", NOW.replace(tzinfo=None), allowed=True)
        self.seed("invalid", NOW)
        self.store._raw.execute("UPDATE investigations SET created_at='invalid' WHERE record_id='invalid'")
        self.store._raw.execute("CREATE TABLE unrelated (value TEXT)")
        self.store._raw.execute("INSERT INTO unrelated VALUES ('preserve')")
        self.store._raw.commit()
        before = [tuple(r) for r in self.store._raw.execute(
            "SELECT * FROM investigations WHERE record_id IN ('recent','legacy','invalid') ORDER BY record_id")]
        result = run_cleanup(self.path, now=NOW)
        self.assertEqual((result.exit_code, result.deleted_count), (0, 2))
        self.assertIsNone(self.store.get("old"))
        self.assertIsNone(self.store.get("exact"))
        self.assertEqual(self.store.get("recent"), recent)
        self.assertEqual(self.store.get("legacy"), naive)
        self.assertEqual(self.store.count(), 3)
        self.assertEqual([tuple(r) for r in self.store._raw.execute(
            "SELECT * FROM investigations ORDER BY record_id")], before)
        self.assertEqual(self.store._raw.execute("SELECT value FROM unrelated").fetchone()[0], "preserve")

    def test_repeated_execution_and_reopening_preserve_deletion_and_tombstone(self) -> None:
        old = self.seed("old", NOW - timedelta(days=100), allowed=True)
        self.assertEqual(run_cleanup(self.path, now=NOW).deleted_count, 1)
        self.assertEqual(run_cleanup(self.path, now=NOW).deleted_count, 0)
        self.store.close()
        self.store.open()
        self.assertIsNone(self.store.get("old"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save(old)

    def test_failures_are_nonzero_content_free_and_close_resources(self) -> None:
        for operation in ("open", "cleanup_expired", "close"):
            with self.subTest(operation=operation):
                store = Mock()
                store.cleanup_expired.return_value = 2
                getattr(store, operation).side_effect = RuntimeError(PRIVATE)
                with patch("src.cleanup_investigations.SqliteInvestigationStore", return_value=store):
                    with self.assertLogs("src.cleanup_investigations", level="INFO") as logs:
                        result = run_cleanup(self.path, now=NOW)
                self.assertEqual(result.exit_code, 1)
                store.close.assert_called_once()
                self.assertNotIn(PRIVATE, str(logs.output))
                self.assertIn("status=failure", str(logs.output))
                if operation == "close":
                    self.assertEqual(result.deleted_count, 2)
                else:
                    self.assertIsNone(result.deleted_count)

    def test_missing_database_fails_without_creating_it(self) -> None:
        absent = Path(self.tmp.name) / "missing" / "wrong.db"
        with self.assertLogs("src.cleanup_investigations", level="ERROR"):
            result = run_cleanup(absent, now=NOW)
        self.assertEqual(result.exit_code, 1)
        self.assertFalse(absent.parent.exists())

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

    def test_module_exit_status_and_logs_in_a_real_subprocess(self) -> None:
        self.seed("ancient", datetime(2000, 1, 1, tzinfo=timezone.utc), allowed=True)
        recent = self.seed("recent", datetime.now(timezone.utc), allowed=True)
        command = [sys.executable, "-B", "-m", "src.cleanup_investigations", "--database", str(self.path)]
        result = subprocess.run(command, cwd=ROOT_DIR, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("deleted_count=1", result.stderr)
        self.assertNotIn(PRIVATE, result.stdout + result.stderr)
        self.assertIsNone(self.store.get("ancient"))
        self.assertEqual(self.store.get("recent"), recent)
        result = subprocess.run(command, cwd=ROOT_DIR, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0)
        self.assertIn("deleted_count=0", result.stderr)
        missing = str(Path(self.tmp.name) / "missing.db")
        failed = subprocess.run(command[:-1] + [missing], cwd=ROOT_DIR,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("status=failure", failed.stderr)
        self.assertFalse(Path(missing).exists())

    def test_database_url_environment_uses_existing_configuration(self) -> None:
        self.seed("old", datetime(2000, 1, 1, tzinfo=timezone.utc))
        environment = os.environ.copy()
        environment["DATABASE_URL"] = "sqlite:///" + str(self.path)
        command = [sys.executable, "-B", "-m", "src.cleanup_investigations"]
        result = subprocess.run(command, cwd=ROOT_DIR, env=environment,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("deleted_count=1", result.stderr)
        self.assertIsNone(self.store.get("old"))

    def test_bootstrap_failure_closes_partial_connection_and_allows_retry(self) -> None:
        path = Path(self.tmp.name) / "bootstrap.db"
        store = SqliteInvestigationStore(path)
        connection = sqlite3.connect(path)
        with patch("src.infrastructure.investigation_store.sqlite3.connect", return_value=connection):
            with patch.object(store, "_migrate", side_effect=RuntimeError(PRIVATE)):
                with self.assertRaises(RuntimeError):
                    store.open()
        self.assertIsNone(store._conn)
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
        try:
            store.open()
            self.assertEqual(store.count(), 0)
        finally:
            store.close()

    def test_close_releases_connection_even_when_final_commit_fails(self) -> None:
        store = SqliteInvestigationStore(self.path)
        connection = Mock()
        connection.commit.side_effect = sqlite3.OperationalError(PRIVATE)
        store._conn = connection
        with self.assertRaises(sqlite3.OperationalError):
            store.close()
        connection.close.assert_called_once()
        self.assertIsNone(store._conn)
        store.close()
        connection.close.assert_called_once()

    def test_sqlite_contention_reports_failure_without_partial_deletion(self) -> None:
        case = self.seed("old", NOW - timedelta(days=100))
        self.store._raw.execute("BEGIN IMMEDIATE")
        try:
            with self.assertLogs("src.cleanup_investigations", level="ERROR"):
                result = run_cleanup(self.path, now=NOW)
            self.assertEqual(result.exit_code, 1)
            self.assertEqual(self.store.get("old"), case)
        finally:
            self.store._raw.rollback()


class SchedulerExampleTest(unittest.TestCase):
    def test_single_daily_utc_timer_and_oneshot_service_configuration(self) -> None:
        directory = ROOT_DIR / "docs" / "operations"
        service_path = directory / "truthlens-retention-cleanup.service"
        timer_path = directory / "truthlens-retention-cleanup.timer"
        service, timer = configparser.ConfigParser(interpolation=None), configparser.ConfigParser(interpolation=None)
        service.read_string(service_path.read_text(encoding="utf-8"))
        timer.read_string(timer_path.read_text(encoding="utf-8"))
        self.assertEqual(service.sections(), ["Unit", "Service"])
        self.assertEqual(timer.sections(), ["Unit", "Timer", "Install"])
        self.assertEqual(timer["Timer"]["OnCalendar"], "*-*-* 02:00:00 UTC")
        self.assertEqual(timer["Timer"]["Unit"], service_path.name)
        self.assertTrue(timer["Timer"].getboolean("Persistent"))
        self.assertEqual(service["Service"]["Type"], "oneshot")
        self.assertEqual(service["Service"]["User"], "truthlens")
        self.assertEqual(service["Service"]["UMask"], "0077")
        self.assertEqual(service["Service"]["StandardError"], "journal")
        command = shlex.split(service["Service"]["ExecStart"])
        self.assertEqual(command, ["/opt/truthlens/.venv/bin/python", "-B", "-m", "src.cleanup_investigations"])
        self.assertEqual(service["Service"]["WorkingDirectory"], "/opt/truthlens")
        self.assertEqual(timer["Install"]["WantedBy"], "timers.target")
        self.assertEqual(len(list(directory.glob("*.timer"))), 1)


if __name__ == "__main__":
    unittest.main()
