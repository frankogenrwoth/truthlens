"""SQLite store for completed investigations — the `store_document` tool.

This is the only write path in TruthLens' investigation pipeline:
`ToolGateway`'s retrieval tools are read-only, so saving a finished
`Investigation` here is a genuine side effect and is gated on human
approval (see `src/infrastructure/approval.py`).

Storage model — one row per investigation in `investigations`:

- identity:    `record_id` (the investigation id), `claim_text`, `mode`
- lifecycle:   `status`, `steps_taken`, `created_at`, `completed_at`
- payloads:    `analysis_json`, `verdict_json`, `evidence_json` — the nested
  domain objects serialized with `dataclasses.asdict`, so a stored record
  round-trips back into the same frozen dataclasses it was written from.

The database path comes from `Settings.sqlite_path` (`DATABASE_URL`,
default `data/truthlens.db`) and is created on `open()` if absent, so the
tool works against a fresh checkout without a migration step.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import AbstractContextManager
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.domain.models import (
    Claim,
    ClaimAnalysis,
    EvidenceDocument,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    SourceReference,
    Verdict,
    VerdictCategory,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS investigations (
    record_id TEXT PRIMARY KEY,
    claim_text TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    steps_taken INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    analysis_json TEXT,
    verdict_json TEXT,
    evidence_json TEXT NOT NULL DEFAULT '[]',
    stored_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_investigations_created
    ON investigations(created_at);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _dumps(value: Any) -> str:
    """Serialize nested domain dataclasses (or a list of them) to JSON."""
    if is_dataclass(value):
        return json.dumps(asdict(value), default=str, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return json.dumps(
            [asdict(item) if is_dataclass(item) else item for item in value],
            default=str,
            ensure_ascii=False,
        )
    return json.dumps(value, default=str, ensure_ascii=False)


def _loads(raw: str | None) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:  # pragma: no cover - only on corrupt rows
        return None


def _parse_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:  # pragma: no cover - only on corrupt rows
        return None


def _restore_analysis(raw: str | None) -> ClaimAnalysis | None:
    data = _loads(raw)
    if not isinstance(data, dict):
        return None
    return ClaimAnalysis(
        claim_summary=str(data.get("claim_summary") or ""),
        entities=[str(item) for item in data.get("entities") or []],
        propositions=[str(item) for item in data.get("propositions") or []],
    )


def _restore_evidence(raw: str | None) -> list[EvidenceDocument]:
    data = _loads(raw) or []
    if not isinstance(data, list):  # pragma: no cover - only on corrupt rows
        return []
    return [
        EvidenceDocument(
            title=str(item.get("title") or ""),
            source=str(item.get("source") or ""),
            url=item.get("url"),
            text=str(item.get("text") or ""),
            score=float(item.get("score") or 0.0),
            metadata={str(k): str(v) for k, v in (item.get("metadata") or {}).items()},
        )
        for item in data
        if isinstance(item, dict)
    ]


def _restore_verdict(raw: str | None) -> Verdict | None:
    data = _loads(raw)
    if not isinstance(data, dict):
        return None
    citations = [
        SourceReference(
            title=str(item.get("title") or ""),
            url=item.get("url"),
            source_type=str(item.get("source_type") or "unknown"),
            provenance=str(item.get("provenance") or ""),
            metadata={str(k): str(v) for k, v in (item.get("metadata") or {}).items()},
        )
        for item in data.get("citations") or []
        if isinstance(item, dict)
    ]
    try:
        category = VerdictCategory(str(data.get("category") or "unverified"))
    except ValueError:
        category = VerdictCategory.UNVERIFIED
    confidence = data.get("confidence")
    return Verdict(
        category=category,
        confidence=float(confidence) if confidence is not None else None,
        explanation=str(data.get("explanation") or ""),
        citations=citations,
    )


def _restore_mode(raw: str) -> RetrievalMode:
    try:
        return RetrievalMode(raw)
    except ValueError:  # pragma: no cover - only on corrupt rows
        return RetrievalMode.GROUNDED


def _restore_status(raw: str) -> InvestigationStatus:
    try:
        return InvestigationStatus(raw)
    except ValueError:  # pragma: no cover - only on corrupt rows
        return InvestigationStatus.COMPLETED


class SqliteInvestigationStore(AbstractContextManager["SqliteInvestigationStore"]):
    """SQLite-backed store of completed investigations.

    Opens (and creates) the schema on `open()`, or lazily on first use —
    the store is typically a container singleton that nobody explicitly
    manages, so requiring a lifecycle call would make every save fail.
    Writes are committed immediately so an approved save survives a crash,
    and re-saving the same investigation id upserts rather than duplicating.
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None

    def __enter__(self) -> SqliteInvestigationStore:
        self.open()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
        return None

    def open(self) -> None:
        """Create the parent dir and schema, then connect. Idempotent."""
        if self._conn is not None:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        self._conn = conn

    def close(self) -> None:
        """Commit and close the connection. Idempotent."""
        if self._conn is not None:
            self._conn.commit()
            self._conn.close()
            self._conn = None

    @property
    def _raw(self) -> sqlite3.Connection:
        """The live connection, opening the database on first access."""
        if self._conn is None:
            self.open()
        assert self._conn is not None  # narrowed by open()
        return self._conn

    def save(self, investigation: Investigation) -> str:
        """Upsert `investigation` and return its record id.

        The record id is the investigation's own id, so re-saving an
        updated run replaces the earlier snapshot instead of appending a
        duplicate.
        """
        try:
            self._raw.execute(
                "INSERT INTO investigations "
                "(record_id, claim_text, mode, status, steps_taken, created_at, "
                " completed_at, analysis_json, verdict_json, evidence_json, stored_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(record_id) DO UPDATE SET "
                "  claim_text = excluded.claim_text, "
                "  mode = excluded.mode, "
                "  status = excluded.status, "
                "  steps_taken = excluded.steps_taken, "
                "  created_at = excluded.created_at, "
                "  completed_at = excluded.completed_at, "
                "  analysis_json = excluded.analysis_json, "
                "  verdict_json = excluded.verdict_json, "
                "  evidence_json = excluded.evidence_json, "
                "  stored_at = excluded.stored_at",
                (
                    investigation.id,
                    investigation.claim.text,
                    investigation.mode.value,
                    investigation.status.value,
                    investigation.steps_taken,
                    investigation.created_at.isoformat(),
                    investigation.completed_at.isoformat()
                    if investigation.completed_at
                    else None,
                    _dumps(investigation.analysis) if investigation.analysis else None,
                    _dumps(investigation.verdict) if investigation.verdict else None,
                    _dumps(investigation.evidence),
                    _now(),
                ),
            )
            self._raw.commit()
        except Exception:
            self._raw.rollback()
            raise
        return investigation.id

    def get(self, record_id: str) -> Investigation | None:
        """Return the stored investigation with `record_id`, else ``None``."""
        row = self._raw.execute(
            "SELECT record_id, claim_text, mode, status, steps_taken, created_at, "
            "       completed_at, analysis_json, verdict_json, evidence_json "
            "FROM investigations WHERE record_id = ?",
            (record_id,),
        ).fetchone()
        if row is None:
            return None
        return self._to_investigation(row)

    def list(self, *, limit: int = 50) -> list[Investigation]:
        """Return the most recently stored investigations, newest first."""
        rows = self._raw.execute(
            "SELECT record_id, claim_text, mode, status, steps_taken, created_at, "
            "       completed_at, analysis_json, verdict_json, evidence_json "
            "FROM investigations ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [self._to_investigation(row) for row in rows]

    def count(self) -> int:
        """Return the number of stored investigations."""
        row = self._raw.execute("SELECT COUNT(*) AS n FROM investigations").fetchone()
        return int(row["n"]) if row is not None else 0

    @staticmethod
    def _to_investigation(row: sqlite3.Row) -> Investigation:
        return Investigation(
            id=row["record_id"],
            claim=Claim(text=row["claim_text"]),
            status=_restore_status(row["status"]),
            steps_taken=int(row["steps_taken"] or 0),
            created_at=_parse_datetime(row["created_at"])
            or datetime.fromisoformat("1970-01-01T00:00:00"),
            completed_at=_parse_datetime(row["completed_at"]),
            mode=_restore_mode(row["mode"]),
            analysis=_restore_analysis(row["analysis_json"]),
            verdict=_restore_verdict(row["verdict_json"]),
            evidence=_restore_evidence(row["evidence_json"]),
        )
