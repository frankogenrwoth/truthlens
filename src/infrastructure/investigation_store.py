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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.domain.memory_matching import matched_terms, meaningful_terms
from src.domain.models import (
    Claim,
    ClaimAnalysis,
    ClaimVerdict,
    EvidenceDocument,
    HistoricalCaseMatch,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    SourceReference,
    SubClaim,
    TextEvidence,
    Verdict,
    VerdictCategory,
)
from src.domain.policies import is_creation_timestamp_provably_expired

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
    sub_claims_json TEXT NOT NULL DEFAULT '[]',
    claim_verdicts_json TEXT NOT NULL DEFAULT '[]',
    text_json TEXT,
    stored_at TEXT NOT NULL,
    memory_reuse_allowed INTEGER NOT NULL DEFAULT 0
        CHECK (memory_reuse_allowed IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_investigations_created
    ON investigations(created_at);
CREATE TABLE IF NOT EXISTS investigation_tombstones (
    record_id TEXT PRIMARY KEY NOT NULL
);
CREATE TRIGGER IF NOT EXISTS protect_deleted_investigation_id
    BEFORE INSERT ON investigations
    WHEN EXISTS (
        SELECT 1 FROM investigation_tombstones WHERE record_id = NEW.record_id
    )
    BEGIN
        SELECT RAISE(ABORT, 'Investigation ID is protected after deletion');
    END;
CREATE TRIGGER IF NOT EXISTS remember_deleted_investigation_id
    AFTER DELETE ON investigations
    BEGIN
        INSERT OR IGNORE INTO investigation_tombstones (record_id)
            VALUES (OLD.record_id);
    END;
"""

#: Columns added after the table was first shipped. `CREATE TABLE IF NOT
#: EXISTS` silently leaves an existing database without them, so `open()`
#: checks `PRAGMA table_info` and adds any that are missing. A fresh
#: database gets them from `_SCHEMA` and skips the migration.
_ADDED_COLUMNS: tuple[tuple[str, str], ...] = (
    ("sub_claims_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("claim_verdicts_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("text_json", "TEXT"),
    (
        "memory_reuse_allowed",
        "INTEGER NOT NULL DEFAULT 0 CHECK (memory_reuse_allowed IN (0, 1))",
    ),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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


def _restore_text(raw: str | None) -> TextEvidence | None:
    data = _loads(raw)
    if not isinstance(data, dict):
        return None
    return TextEvidence(
        text=str(data.get("text") or ""),
        raw_text=str(data.get("raw_text") or ""),
        char_count=int(data.get("char_count") or 0),
        truncated=bool(data.get("truncated")),
        content_hash=str(data.get("content_hash") or ""),
    )


def _restore_sub_claims(raw: str | None) -> list[SubClaim]:
    data = _loads(raw) or []
    if not isinstance(data, list):  # pragma: no cover - only on corrupt rows
        return []
    return [
        SubClaim(
            claim_id=str(item.get("claim_id") or f"c{index}"),
            text=str(item.get("text") or ""),
            source_span=item.get("source_span"),
            entities=[str(value) for value in item.get("entities") or []],
            search_hints=[str(value) for value in item.get("search_hints") or []],
        )
        for index, item in enumerate(data, start=1)
        if isinstance(item, dict)
    ]


def _restore_one_sub_claim(raw: Any, fallback_id: str = "") -> SubClaim:
    if not isinstance(raw, dict):
        return SubClaim(claim_id=fallback_id, text="")
    return SubClaim(
        claim_id=str(raw.get("claim_id") or fallback_id),
        text=str(raw.get("text") or ""),
        source_span=raw.get("source_span"),
        entities=[str(value) for value in raw.get("entities") or []],
        search_hints=[str(value) for value in raw.get("search_hints") or []],
    )


def _restore_claim_verdicts(raw: str | None) -> list[ClaimVerdict]:
    data = _loads(raw) or []
    if not isinstance(data, list):  # pragma: no cover - only on corrupt rows
        return []
    return [
        ClaimVerdict(
            sub_claim=_restore_one_sub_claim(item.get("sub_claim")),
            verdict=_restore_verdict(_dumps(item.get("verdict")))
            or Verdict(category=VerdictCategory.UNVERIFIED),
            assessment=str(item.get("assessment") or ""),
            evidence=_restore_evidence(_dumps(item.get("evidence"))),
            tool_calls=[dict(call) for call in item.get("tool_calls") or []],
            iterations=int(item.get("iterations") or 0),
            stop_reason=str(item.get("stop_reason") or ""),
        )
        for item in data
        if isinstance(item, dict)
    ]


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

    #: Columns every read maps back into an `Investigation`, in one place
    #: so `get` and `list` cannot drift apart.
    _COLUMNS = (
        "record_id, claim_text, mode, status, steps_taken, created_at, "
        "completed_at, analysis_json, verdict_json, evidence_json, "
        "sub_claims_json, claim_verdicts_json, text_json, memory_reuse_allowed"
    )

    # Shared raw-row eligibility gate for both recent candidates and ranking.
    _MEMORY_ELIGIBILITY = (
        "memory_reuse_allowed = 1 "
        "AND typeof(memory_reuse_allowed) = 'integer' "
        "AND typeof(record_id) = 'text' AND length(trim(record_id)) > 0 "
        "AND NOT EXISTS (SELECT 1 FROM investigation_tombstones "
        "WHERE investigation_tombstones.record_id = investigations.record_id) "
        "AND memory_candidate_created_utc(created_at) IS NOT NULL "
    )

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
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            conn.executescript(_SCHEMA)
            self._migrate(conn)
            conn.commit()
        except Exception:
            conn.close()
            raise
        self._conn = conn

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        """Add any column a pre-existing database is missing.

        `CREATE TABLE IF NOT EXISTS` is a no-op on an existing table, so a
        database written by an earlier version keeps its old shape and every
        write naming a newer column would fail. Checking is cheap and runs
        once per process.
        """
        existing = {
            str(row["name"]) for row in conn.execute("PRAGMA table_info(investigations)")
        }
        for column, definition in _ADDED_COLUMNS:
            if column not in existing:
                conn.execute(
                    f"ALTER TABLE investigations ADD COLUMN {column} {definition}"
                )

    def close(self) -> None:
        """Commit and close the connection. Idempotent."""
        if self._conn is not None:
            conn = self._conn
            self._conn = None
            try:
                conn.commit()
            finally:
                conn.close()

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
        duplicate. Inserts retain the supplied `created_at`; upserts preserve
        the original persisted timestamp as the retention anchor.

        Inserts persist the supplied consent flag (false by default). Upserts
        preserve stored consent, even when this object has a stale flag;
        only `set_memory_reuse_permission` changes an existing case's consent.
        Previously deleted IDs raise `sqlite3.IntegrityError`, enforced by
        SQLite even for stale objects or saves through another connection.
        """
        try:
            self._raw.execute(
                "INSERT INTO investigations "
                "(record_id, claim_text, mode, status, steps_taken, created_at, "
                " completed_at, analysis_json, verdict_json, evidence_json, "
                " sub_claims_json, claim_verdicts_json, text_json, stored_at, "
                " memory_reuse_allowed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(record_id) DO UPDATE SET "
                "  claim_text = excluded.claim_text, "
                "  mode = excluded.mode, "
                "  status = excluded.status, "
                "  steps_taken = excluded.steps_taken, "
                "  completed_at = excluded.completed_at, "
                "  analysis_json = excluded.analysis_json, "
                "  verdict_json = excluded.verdict_json, "
                "  evidence_json = excluded.evidence_json, "
                "  sub_claims_json = excluded.sub_claims_json, "
                "  claim_verdicts_json = excluded.claim_verdicts_json, "
                "  text_json = excluded.text_json, "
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
                    _dumps(investigation.sub_claims),
                    _dumps(investigation.claim_verdicts),
                    _dumps(investigation.text_evidence)
                    if investigation.text_evidence
                    else None,
                    _now(),
                    int(investigation.memory_reuse_allowed),
                ),
            )
            self._raw.commit()
        except Exception:
            self._raw.rollback()
            raise
        return investigation.id

    def delete(self, record_id: str) -> bool:
        """Delete and permanently protect one ID in the same transaction."""
        conn = self._raw
        try:
            cursor = conn.execute(
                "DELETE FROM investigations WHERE record_id = ?", (record_id,)
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return cursor.rowcount > 0

    def cleanup_expired(self, *, now: datetime | None = None) -> int:
        """Delete provably expired cases atomically; return the deletion count.

        Requires explicit invocation; no scheduler or automatic cleanup runs.
        Invalid or timezone-naive creation timestamps are retained. Consent,
        completion time and last-save time never extend the retention period.
        The deletion trigger protects removed IDs in this same transaction.
        """
        current = now if now is not None else datetime.now(timezone.utc)
        if current.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        conn = self._raw
        try:
            # Lock before scanning so concurrent writes cannot replace a case
            # between the eligibility check and its deletion.
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT record_id, created_at FROM investigations"
            ).fetchall()
            deleted = 0
            for row in rows:
                created_at = _parse_datetime(row["created_at"])
                if created_at is None or not is_creation_timestamp_provably_expired(
                    created_at, now=current
                ):
                    continue
                cursor = conn.execute(
                    "DELETE FROM investigations WHERE record_id = ?",
                    (row["record_id"],),
                )
                deleted += cursor.rowcount
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return deleted

    def set_memory_reuse_permission(self, record_id: str, *, allowed: bool) -> bool:
        """Record explicit operator consent, leaving payloads/timestamps intact."""
        conn = self._raw
        try:
            cursor = conn.execute(
                "UPDATE investigations SET memory_reuse_allowed = ? "
                "WHERE record_id = ?",
                (int(allowed), record_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return cursor.rowcount > 0

    def get(self, record_id: str) -> Investigation | None:
        """Return the stored investigation with `record_id`, else ``None``."""
        row = self._raw.execute(
            f"SELECT {self._COLUMNS} FROM investigations WHERE record_id = ?",
            (record_id,),
        ).fetchone()
        if row is None:
            return None
        return self._to_investigation(row)

    def list(self, *, limit: int = 50) -> list[Investigation]:
        """Return the most recently stored investigations, newest first."""
        rows = self._raw.execute(
            f"SELECT {self._COLUMNS} FROM investigations "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [self._to_investigation(row) for row in rows]

    def list_memory_candidates(self, *, now: datetime | None = None) -> list[Investigation]:
        """Read up to five eligible cases, newest UTC creation time then ID.

        Historical cases are context only; this method performs no relevance
        ranking and supplies no evidence to the verification workflow.
        Filtering precedes LIMIT, and only the bounded result is hydrated.
        """
        conn = self._memory_candidate_connection(now=now)
        rows = conn.execute(
            f"SELECT {self._COLUMNS} FROM investigations "
            f"WHERE {self._MEMORY_ELIGIBILITY} "
            "ORDER BY memory_candidate_created_utc(created_at) DESC, record_id ASC "
            "LIMIT 5"
        ).fetchall()
        return [self._to_investigation(row) for row in rows]

    def search_memory_cases(
        self, claim_text: str, *, now: datetime | None = None
    ) -> list[HistoricalCaseMatch]:
        """Rank every eligible claim in SQLite, hydrating at most five leads.

        Reads only IDs, original claim text and creation timestamps. Consent
        and retention are checked afresh on every call, including before
        cleanup. No verdicts, evidence or workflow instructions are returned.
        """
        conn = self._memory_candidate_connection(now=now)
        query_terms = meaningful_terms(claim_text)
        if not query_terms:
            return []

        def relevance(raw: Any) -> int:
            return len(matched_terms(query_terms, raw)) if isinstance(raw, str) else 0

        conn.create_function("memory_claim_relevance", 1, relevance, deterministic=True)
        rows = conn.execute(
            "SELECT record_id, claim_text, created_at, "
            "memory_claim_relevance(claim_text) AS relevance_score FROM investigations "
            f"WHERE {self._MEMORY_ELIGIBILITY} "
            "AND memory_claim_relevance(claim_text) > 0 "
            "ORDER BY relevance_score DESC, "
            "memory_candidate_created_utc(created_at) DESC, record_id ASC LIMIT 5"
        ).fetchall()
        results = []
        for row in rows:
            created_at = _parse_datetime(row["created_at"])
            assert created_at is not None  # validated by shared eligibility gate
            results.append(HistoricalCaseMatch(
                record_id=row["record_id"], claim=Claim(text=row["claim_text"]),
                created_at=created_at, score=row["relevance_score"],
                matched_terms=matched_terms(query_terms, row["claim_text"]),
            ))
        return results

    def _memory_candidate_connection(self, *, now: datetime | None) -> sqlite3.Connection:
        """Register the shared retention check with one fixed clock per read."""
        current = now if now is not None else datetime.now(timezone.utc)
        if current.utcoffset() is None:
            raise ValueError("now must be timezone-aware")

        def eligible_created_utc(raw: Any) -> str | None:
            # Inspect raw timestamps before restoration can supply fallbacks.
            if not isinstance(raw, str):
                return None
            created_at = _parse_datetime(raw)
            if created_at is None or created_at.utcoffset() is None:
                return None
            try:
                if is_creation_timestamp_provably_expired(created_at, now=current):
                    return None
                return created_at.astimezone(timezone.utc).isoformat(timespec="microseconds")
            except (ValueError, OverflowError):
                return None

        conn = self._raw
        # SQLite evaluates the shared Python policy without loading historical
        # rows/payloads into application memory. The clock is fixed per call.
        conn.create_function("memory_candidate_created_utc", 1, eligible_created_utc,
                             deterministic=True)
        return conn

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
            text_evidence=_restore_text(row["text_json"]),
            sub_claims=_restore_sub_claims(row["sub_claims_json"]),
            claim_verdicts=_restore_claim_verdicts(row["claim_verdicts_json"]),
            memory_reuse_allowed=bool(row["memory_reuse_allowed"]),
        )
