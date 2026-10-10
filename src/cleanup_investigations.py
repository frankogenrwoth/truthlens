"""Standalone retention job; no API, agents or background threads are started."""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from src.config import ROOT_DIR, load_settings
from src.infrastructure.investigation_store import SqliteInvestigationStore


_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class CleanupResult:
    started_at: datetime
    completed_at: datetime
    deleted_count: int | None
    exit_code: int


def run_cleanup(database: str | Path, *, now: datetime | None = None) -> CleanupResult:
    """Invoke existing transactional cleanup and always close the owned store.

    Relative paths resolve against the project root, independent of a
    scheduler's working directory. Refuse a missing database rather than
    silently creating an empty one at an incorrectly configured path.
    Only aggregate counts and UTC times are logged, never exception details.
    """
    started = datetime.now(timezone.utc)
    _LOGGER.info("cleanup_started started_at=%s status=running", started.isoformat())
    deleted: int | None = None
    exit_code = 0
    try:
        path = Path(database)
        if not path.is_absolute():
            path = ROOT_DIR / path
        if not path.is_file():
            raise FileNotFoundError("Configured investigation database does not exist")
        store = SqliteInvestigationStore(path)
        try:
            store.open()
            deleted = store.cleanup_expired(now=now)
        finally:
            store.close()
    except Exception:  # noqa: BLE001 -- report safely to unattended operators
        exit_code = 1
    completed = datetime.now(timezone.utc)
    log = _LOGGER.info if exit_code == 0 else _LOGGER.error
    log("cleanup_completed started_at=%s completed_at=%s deleted_count=%s status=%s",
        started.isoformat(), completed.isoformat(),
        deleted if deleted is not None else "unknown",
        "success" if exit_code == 0 else "failure")
    return CleanupResult(started, completed, deleted, exit_code)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Delete provably expired investigations (90 days).")
    parser.add_argument("--database", type=Path,
                        help="Override DATABASE_URL with a SQLite file path; relative to project root")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        database = args.database if args.database is not None else load_settings().sqlite_path
    except Exception:  # noqa: BLE001 -- configuration may contain sensitive values
        timestamp = datetime.now(timezone.utc).isoformat()
        _LOGGER.info("cleanup_started started_at=%s status=running", timestamp)
        _LOGGER.error("cleanup_completed started_at=%s completed_at=%s "
                      "deleted_count=unknown status=failure", timestamp, timestamp)
        return 1
    return run_cleanup(database).exit_code


if __name__ == "__main__":
    raise SystemExit(main())
