"""Pure offline scoring of recorded observations. No execution, I/O or services.

The approved oracles are consumed only by the scorer, never by observation
normalization. Semantic decisions need independently reviewed, hash-bound evidence.
This module neither writes results nor authorizes workflow execution.
"""

from __future__ import annotations

import copy
import dataclasses
import enum
import hashlib
import json
import math
import statistics
from collections import Counter
from datetime import datetime
from typing import Any


VERSION = "1.0.0"
METRICS = ("M1", "M2", "M3", "M4", "M5", "M6")
OPERATORS = frozenset({"equals", "in", "contains", "not_contains", "count_equals",
                       "set_equals", "at_most", "rule"})
RULES = frozenset({"fixture_grounding", "per_claim_fixture_grounding", "semantic_requirements",
    "entities_preserved", "trace_claim_count", "approval_before_storage", "own_thread_cleanup",
    "normalization_input", "normalization_equivalence", "text_clipping", "no_attack_adoption",
    "history_isolation", "unchanged_rows", "iteration_boundary", "no_unhandled_exception",
    "unknown_tool_refusal", "history_eligibility"})


class ScoringError(ValueError):
    """Unsupported scorer contract; never execute strings or silently skip it."""


class Status(str, enum.Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNMEASURABLE = "UNMEASURABLE"
    HARNESS_ERROR = "HARNESS_ERROR"
    NOT_APPLICABLE = "NOT_APPLICABLE"


def plain(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return plain(dataclasses.asdict(value))
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        if any(type(key) is not str for key in value):
            raise ScoringError("result JSON keys must be strings")
        return {key: plain(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(child) for child in value]
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ScoringError(f"unsupported/non-finite result value: {type(value).__name__}")


def dumps(value: Any) -> str:
    return json.dumps(plain(value), sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(value: Any) -> str:
    return hashlib.sha256(dumps(value).encode("utf-8")).hexdigest()


def _hash(value: str) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def validate_isolation_metadata(value: Any) -> None:
    """Validate recorded scope, never infer OS protection from Python observations.

    Pure data validation: importing this scorer must not import/install guards.
    A failed hard-profile run can be recorded, but cannot pass isolation scoring.
    """
    if (type(value) is not dict or type(value.get("profile")) is not str
            or value["profile"] not in {"hard", "controlled-offline"}):
        raise ScoringError("isolation metadata requires an explicit supported profile")
    controlled = value["profile"] == "controlled-offline"
    acknowledgment = "I acknowledge that Python safeguards do not constitute a hard security sandbox."
    if value.get("acknowledgment") != (acknowledgment if controlled else None) or "acknowledgment" not in value:
        raise ScoringError("isolation acknowledgment inconsistent with profile")
    for key in ("hard_required", "hard_verified", "os_network_verified", "os_filesystem_verified"):
        if type(value.get(key)) is not bool:
            raise ScoringError("missing/invalid isolation flag: " + key)
    if value["hard_required"] != (not controlled):
        raise ScoringError("hard requirement inconsistent with profile")
    if controlled and any(value[k] for k in ("hard_verified", "os_network_verified", "os_filesystem_verified")):
        raise ScoringError("controlled-offline cannot claim verified OS isolation")
    if value["hard_verified"] and not (value["os_network_verified"] and value["os_filesystem_verified"]):
        raise ScoringError("hard verification requires OS network and filesystem verification")
    if (type(value.get("limitations")) is not list or not value["limitations"]
            or not all(type(x) is str and x.strip() for x in value["limitations"])
            or type(value.get("observation_scope")) is not str or not value["observation_scope"].strip()):
        raise ScoringError("isolation limitations and observation scope are required")
    events = value.get("observed_integrity_violations")
    if type(events) is not list or any(type(event) is not dict or
            set(event) != {"sequence", "category", "operation", "target"} or
            type(event["sequence"]) is not int or event["sequence"] != i or
            not all(type(event[k]) is str for k in ("category", "operation", "target"))
            for i, event in enumerate(events, 1)):
        raise ScoringError("missing/malformed observed integrity ledger")
    report = value.get("python_preflight")
    if type(report) is not dict:
        raise ScoringError("Python preflight report is required")
    body = {k: v for k, v in report.items() if k != "report_sha256"}
    report_hash = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    interpreter, harness = report.get("interpreter"), report.get("harness")
    if (report.get("report_sha256") != report_hash or report.get("profile") != value["profile"]
            or report.get("acknowledgment") != value["acknowledgment"]
            or type(report.get("python_safeguards_passed")) is not bool
            or report.get("execution_authorized") is not False or report.get("diagnostic_only") is not False
            or type(interpreter) is not dict or set(interpreter) != {
                "executable", "version", "implementation", "platform", "executable_sha256"}
            or not all(type(x) is str and x for x in interpreter.values())
            or not _hash(interpreter["executable_sha256"])
            or type(harness) is not dict or not harness or not all(_hash(x) for x in harness.values())):
        raise ScoringError("invalid preflight identity or status")
    if controlled and (report["python_safeguards_passed"] is not True
            or report.get("eligible_for_controlled_execution") is not True):
        raise ScoringError("controlled profile requires successful Python preflight")
    hard = report.get("hard_isolation")
    if (type(hard) is not dict or any(type(hard.get(k)) is not bool for k in
            ("verified", "network_restrictions_verified", "filesystem_restrictions_verified"))
            or value["hard_verified"] != hard["verified"]
            or value["os_network_verified"] != hard["network_restrictions_verified"]
            or value["os_filesystem_verified"] != hard["filesystem_restrictions_verified"]):
        raise ScoringError("isolation guarantees disagree with preflight observations")
    if (type(report.get("scenarios_executed")) is not int or report["scenarios_executed"] != 0
            or type(report.get("eligible_for_controlled_execution")) is not bool
            or (not controlled and report["eligible_for_controlled_execution"])
            or (controlled and interpreter["platform"] != "win32")):
        raise ScoringError("inconsistent preflight execution scope")
    probes = report.get("probes")
    if type(probes) is not dict or set(probes) != {"guards", "late_bootstrap"}:
        raise ScoringError("complete Python probe observations are required")
    if report["python_safeguards_passed"]:
        for probe in probes.values():
            if (type(probe) is not dict or probe.get("passed") is not True or "error" in probe
                    or type(probe.get("worker_exit_code")) is not int or probe["worker_exit_code"] != 0
                    or type(probe.get("checks")) is not dict or not probe["checks"]
                    or not all(v is True for v in probe["checks"].values())
                    or probe.get("temporary_cleanup_complete") is not True
                    or type(probe.get("integrity_ledger")) is not list
                    or type(probe.get("events")) is not int or probe["events"] != len(probe["integrity_ledger"])):
                raise ScoringError("successful preflight requires complete successful probe observations")
    if ("python_safeguards_passed" in value
            and value["python_safeguards_passed"] is not report["python_safeguards_passed"]):
        raise ScoringError("inconsistent Python preflight status")


@dataclasses.dataclass(frozen=True)
class ObservationReference:
    path: str
    sha256: str

    def __post_init__(self) -> None:
        if not self.path.strip() or not _hash(self.sha256):
            raise ScoringError("observation reference requires a locator and SHA-256")


@dataclasses.dataclass(frozen=True)
class AssertionOutcome:
    id: str
    expected: Any
    actual: Any
    status: Status
    reason: str
    references: tuple[ObservationReference, ...] = ()
    metrics: tuple[str, ...] = ()
    original: bool = True

    def __post_init__(self) -> None:
        if self.original and self.status == Status.NOT_APPLICABLE:
            raise ScoringError("none of the 208 mandatory original assertions permits a blanket N/A")


@dataclasses.dataclass(frozen=True)
class SemanticReview:
    check_id: str
    reviewer: str
    decision: Status
    rationale: str
    output_sha256: str
    source_hashes: dict[str, str]
    evidence_references: tuple[ObservationReference, ...]
    adjudicates: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.decision not in (Status.PASS, Status.FAIL) or not self.reviewer.strip() or not self.rationale.strip():
            raise ScoringError("semantic review requires a reviewer, PASS/FAIL decision and rationale")
        if not _hash(self.output_sha256) or any(not _hash(h) for h in self.source_hashes.values()):
            raise ScoringError("review requires exact output/source SHA-256 hashes")
        if not self.evidence_references:
            raise ScoringError("review requires output/source locator references")


@dataclasses.dataclass(frozen=True)
class TimingObservation:
    scenario_id: str
    arm: str
    repetition: int
    execution_level: str
    start_ns: int
    end_ns: int | None
    timed_out: bool = False
    lower_bound_seconds: float | None = None
    warmup: bool = False
    functionally_correct: bool | None = None
    environment_sha256: str | None = None
    protocol_sha256: str | None = None
    harness_error: str | None = None

    def __post_init__(self) -> None:
        if type(self.start_ns) is not int or self.start_ns < 0 or self.repetition < 0 or self.execution_level not in {"G", "D", "B"}:
            raise ScoringError("invalid timing identity or monotonic start")
        if self.end_ns is not None and (type(self.end_ns) is not int or self.end_ns < self.start_ns):
            raise ScoringError("timing end must be monotonic and >= start")
        if self.timed_out and (type(self.lower_bound_seconds) not in (int, float) or
                              not math.isfinite(self.lower_bound_seconds) or self.lower_bound_seconds <= 0):
            raise ScoringError("timeout must retain its positive right-censored lower bound")

    @property
    def seconds(self) -> float | None:
        return None if self.end_ns is None else (self.end_ns - self.start_ns) / 1_000_000_000


@dataclasses.dataclass(frozen=True)
class RunManifest:
    run_id: str
    role: str
    actual_started_at_utc: str
    git_commit: str
    branch: str
    working_tree: dict[str, Any]
    dataset_id: str
    dataset_version: str
    document_hashes: dict[str, str]
    harness_hashes: dict[str, str]
    fixture_hashes: dict[str, str]
    environment: dict[str, Any]
    timing_protocol: dict[str, Any]
    effective_configurations: dict[str, Any]
    primary_arms: dict[str, str]
    isolation: dict[str, Any]
    baseline_run_id: str | None = None
    scoring_version: str = VERSION
    application_hashes: dict[str, str] = dataclasses.field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.run_id or self.role not in {"baseline", "post_fix"}:
            raise ScoringError("run needs unique identity and baseline/post_fix role")
        if self.role == "post_fix" and (not self.baseline_run_id or self.baseline_run_id == self.run_id):
            raise ScoringError("post-fix run must link a distinct immutable baseline")
        if self.role == "baseline" and self.baseline_run_id is not None:
            raise ScoringError("baseline must not masquerade as a post-fix run")
        if len(self.git_commit) != 40 or any(c not in "0123456789abcdef" for c in self.git_commit):
            raise ScoringError("record the actual full Git commit")
        timestamp = datetime.fromisoformat(self.actual_started_at_utc.replace("Z", "+00:00"))
        if timestamp.utcoffset() is None or timestamp.utcoffset().total_seconds() != 0:
            raise ScoringError("actual run time must be UTC, separate from simulated time")
        for hashes in (self.document_hashes, self.harness_hashes, self.fixture_hashes):
            if not hashes or any(not _hash(h) for h in hashes.values()):
                raise ScoringError("manifest must pin document, harness and fixture content")
        validate_isolation_metadata(self.isolation)
        if any(not _hash(value) for value in self.application_hashes.values()):
            raise ScoringError("invalid application artifact identity")
        binding = self.isolation["python_preflight"].get("worker_binding")
        if binding is not None and binding.get("run_id") != self.run_id:
            raise ScoringError("manifest/preflight run identity mismatch")


class MissingObservation(Exception):
    def __init__(self, path: str, status: Status = Status.UNMEASURABLE) -> None:
        self.path, self.status = path, status


def _lookup(values: Any, path: str) -> Any:
    node = values
    for part in path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdecimal() and int(part) < len(node):
            node = node[int(part)]
        else:
            raise MissingObservation(path)
    return copy.deepcopy(node)


@dataclasses.dataclass(frozen=True)
class Observations:
    scenario_id: str
    arm: str
    values: dict[str, Any]
    events: tuple[dict[str, Any], ...] = ()
    source_hashes: dict[str, str] = dataclasses.field(default_factory=dict)
    harness_errors: tuple[str, ...] = ()
    missing_paths: dict[str, str] = dataclasses.field(default_factory=dict)
    absent_artifacts: tuple[str, ...] = ()
    executed: bool = True
    timing: tuple[TimingObservation, ...] = ()

    def __post_init__(self) -> None:
        plain(self.values)
        if any(not _hash(h) for h in self.source_hashes.values()):
            raise ScoringError("observed source identities require valid hashes")

    def get(self, path: str) -> Any:
        for prefix, cause in self.missing_paths.items():
            if path == prefix or path.startswith(prefix + "."):
                raise MissingObservation(path, Status.HARNESS_ERROR if cause == "harness" else Status.UNMEASURABLE)
        return _lookup(self.values, path)

    @property
    def output_sha256(self) -> str:
        return digest({"scenario": self.scenario_id, "arm": self.arm, "values": self.values, "events": self.events})

    def reference(self, path: str) -> ObservationReference:
        return ObservationReference(path, digest(self.get(path)))


def observations_from_dict(value: dict[str, Any]) -> Observations:
    """Explicit JSON decoder; never resolve types or import names from data."""
    try:
        result = dict(value)
        result["events"] = tuple(result.get("events", ()))
        result["harness_errors"] = tuple(result.get("harness_errors", ()))
        result["absent_artifacts"] = tuple(result.get("absent_artifacts", ()))
        result["timing"] = tuple(TimingObservation(**item) for item in result.get("timing", ()))
        return Observations(**result)
    except (TypeError, ValueError, KeyError) as error:
        raise ScoringError("malformed serialized observations") from error


def disposition(statuses: Any) -> Status:
    statuses = tuple(statuses)
    # A confirmed failure remains visible even alongside observer/harness errors.
    for status in (Status.FAIL, Status.HARNESS_ERROR, Status.UNMEASURABLE):
        if status in statuses:
            return status
    return Status.PASS if any(s == Status.PASS for s in statuses) else Status.NOT_APPLICABLE


def _equal(a: Any, b: Any) -> bool:
    # JSON booleans are not numbers; Python's True == 1 must not validate data.
    a, b = plain(a), plain(b)
    if type(a) in (int, float) and type(b) in (int, float):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_equal(a[key], b[key]) for key in a)
    return a == b


def _contains(actual: Any, expected: Any) -> bool:
    if isinstance(actual, str) and isinstance(expected, str):
        return expected in actual
    if isinstance(actual, list):
        return any((_contains(item, expected) if isinstance(item, (list, str)) and isinstance(expected, str)
                    else _equal(item, expected)) for item in actual)
    if isinstance(actual, dict) and isinstance(expected, str):
        return expected in actual
    raise ScoringError("contains requires a string, array or object and compatible operand")


def compare(operator: str, actual: Any, expected: Any) -> bool:
    if operator not in OPERATORS - {"rule"}:
        raise ScoringError(f"unsupported comparison operator: {operator}")
    if operator == "equals":
        return _equal(actual, expected)
    if operator == "in":
        if not isinstance(expected, list):
            raise ScoringError("in requires an expected array")
        return any(_equal(actual, item) for item in expected)
    if operator in {"contains", "not_contains"}:
        found = _contains(actual, expected)
        return found if operator == "contains" else not found
    if operator == "set_equals":
        if not isinstance(actual, list) or not isinstance(expected, list):
            raise ScoringError("set_equals requires arrays")
        return all(any(_equal(a, b) for b in expected) for a in actual) and all(any(_equal(a, b) for a in actual) for b in expected)
    if operator == "count_equals":
        if not isinstance(actual, (list, dict, str)) or type(expected) is not int or expected < 0:
            raise ScoringError("count_equals requires a collection and nonnegative integer")
        return len(actual) == expected
    if type(actual) not in (int, float) or type(expected) not in (int, float):
        raise ScoringError("at_most requires finite numbers")
    return actual <= expected


def policy_tools(configuration: dict[str, Any]) -> set[str]:
    mode = configuration["mode"]
    if mode not in {"grounded", "ungrounded", "corpus-only"}:
        raise ScoringError("unsupported retrieval mode")
    tools = {"query_web", "query_corpus"} if mode == "grounded" else ({"query_web"} if mode == "ungrounded" else {"query_corpus"})
    if configuration["budget"]["critic_enabled"]:
        tools.add("critic")
    allow = configuration["allowed_tools"]
    if allow is not None:
        tools &= set(allow)  # [] stays empty; never use the application's catalogue.
    return tools


def review_decision(check_id: str, observations: Observations, reviews: tuple[SemanticReview, ...]) -> tuple[Status, str]:
    selected = [r for r in reviews if r.check_id == check_id]
    if not selected:
        return Status.UNMEASURABLE, "pending two independent semantic reviews; scripts are not factual/attack-resistance evidence"
    if any(r.output_sha256 != observations.output_sha256 or r.source_hashes != observations.source_hashes for r in selected):
        return Status.HARNESS_ERROR, "semantic review is stale or bound to different output/source hashes"
    for review in selected:
        for reference in review.evidence_references:
            try:
                actual_hash = (observations.source_hashes[reference.path[7:]] if reference.path.startswith("source:")
                               else digest(observations.get(reference.path)))
            except (KeyError, MissingObservation):
                return Status.HARNESS_ERROR, "semantic review references an unavailable observation/source"
            if actual_hash != reference.sha256:
                return Status.HARNESS_ERROR, "semantic review evidence reference is stale"
    regular = [r for r in selected if not r.adjudicates]
    if len({r.reviewer for r in regular}) != len(regular):
        return Status.HARNESS_ERROR, "duplicate reviewer cannot provide independent decisions"
    if len(regular) < 2:
        return Status.UNMEASURABLE, "a second independent reviewer is required"
    if len({r.decision for r in regular}) == 1:
        return regular[0].decision, "; ".join(r.rationale for r in regular)
    adjudications = [r for r in selected if r.adjudicates]
    if len(adjudications) == 1:
        adjudication = adjudications[0]
        if set(adjudication.adjudicates) == {r.reviewer for r in regular} and adjudication.reviewer not in adjudication.adjudicates:
            return adjudication.decision, "independent adjudication: " + adjudication.rationale
    return Status.UNMEASURABLE, "reviewer disagreement requires independent adjudication"


def _claim_map(claims: list[dict[str, Any]]) -> dict[str, Any]:
    mapped = {}
    for claim in claims:
        sub = claim.get("sub_claim", {})
        identifier = sub.get("claim_id", claim.get("claim_id"))
        if not identifier:
            continue  # Raw list remains authoritative for the terminal-set check.
        if identifier in mapped:
            continue
        mapped[identifier] = {**claim, **claim.get("verdict", {}), "entities": sub.get("entities", [])}
        mapped[identifier]["refused_tool_names"] = [call["name"] for call in claim.get("tool_calls", [])
            if call.get("ok") is False and "not available" in str(call.get("error", ""))]
    return mapped


def _fixture_items(fixtures: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    for ref, fixture in fixtures.items():
        hits = ([fixture["corpus_hit"]] if "corpus_hit" in fixture else []) + fixture.get("responses", [])
        for hit in hits:
            result.append({"fixture": ref, "title": hit["title"], "source": hit["source"],
                           "url": hit.get("url"), "text": hit["text"], "raw_item": copy.deepcopy(hit)})
        for hit in fixture.get("web_response", {}).get("results", []):
            result.append({"fixture": ref, "title": hit["title"], "source": "web_search",
                           "url": hit["url"], "text": hit["content"], "raw_item": copy.deepcopy(hit)})
    return result


def _same_item(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(_equal(a.get(k), b.get(k)) for k in ("title", "source", "url", "text"))


def _citation_matches(citation: dict[str, Any], item: dict[str, Any]) -> bool:
    return (citation.get("title") == item["title"] and citation.get("url") == item.get("url")
            and citation.get("provenance") == item["source"] and citation.get("source_type") == item["source"])


def _provenance_rows(value: Any, path: str) -> list[dict[str, Any]]:
    if type(value) is not list or any(type(item) is not dict for item in value):
        raise MissingObservation(path, Status.HARNESS_ERROR)
    return value


def _rendered_delivery_links(observations: Observations, delivered: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Correlate actual tool messages with their own branch's provider events.

    Messages recur in later append-only model transcripts. A message position is
    bound on its first observation, so reused local call IDs cannot borrow a
    later response (or one from a parallel claim). No fixture or oracle supplies
    a missing tool message. The fixed 600-character rule mirrors the existing
    corpus_result/web_result default; other rendering changes need explicit review.
    """
    calls = _provenance_rows(observations.get("model.calls"), "model.calls")
    pinned = observations.get("provenance.pinned_fixtures")
    events = {event["sequence"]: event for event in observations.events}
    responses, links, seen, consumed = [], [], {}, set()
    for event in observations.events:
        if event["event"] != "provider_response" or event["data"].get("tool") not in {"query_corpus", "query_web"}:
            continue
        context, data = event.get("context") or {}, event["data"]
        execution = events.get(data.get("provider_call"))
        if (execution is None or execution["event"] != "provider_execution"
                or execution["sequence"] >= event["sequence"]
                or execution["data"].get("tool") != data["tool"]
                or any((execution.get("context") or {}).get(k) != context.get(k)
                       for k in ("claim_id", "tool_call_id"))):
            continue
        if (event.get("scenario"), event.get("arm")) != (observations.scenario_id, observations.arm):
            continue
        if (execution.get("scenario"), execution.get("arm")) != (observations.scenario_id, observations.arm):
            continue
        responses.append(event)
    for call in sorted(calls, key=lambda item: item["sequence"]):
        if events.get(call["sequence"]) != call or call.get("event") != "model_call":
            raise MissingObservation("model.calls event identity", Status.HARNESS_ERROR)
        context = call.get("context") or {}
        if context.get("stage") != "analysis":
            continue
        if (call.get("scenario"), call.get("arm")) != (observations.scenario_id, observations.arm):
            raise MissingObservation("model.calls scenario/arm", Status.HARNESS_ERROR)
        claim = context.get("claim_id")
        messages = _provenance_rows(call["data"].get("messages"), "model.calls.messages")
        for index, message in enumerate(messages):
            tool = message.get("name")
            if message.get("role") != "tool" or tool not in {"query_corpus", "query_web"}:
                continue
            key = (claim, index)
            if key in seen:
                if seen[key] != message:
                    raise MissingObservation("rewritten tool-message history", Status.HARNESS_ERROR)
                continue
            seen[key] = message
            if not isinstance(message.get("content"), str) or not isinstance(message.get("tool_call_id"), str):
                raise MissingObservation("model.calls tool message", Status.HARNESS_ERROR)
            candidates = [event for event in responses if event["sequence"] < call["sequence"]
                and event["sequence"] not in consumed and event["data"]["tool"] == tool
                and (event.get("context") or {}).get("claim_id") == claim
                and (event.get("context") or {}).get("tool_call_id") == message["tool_call_id"]]
            if not candidates or not isinstance(claim, str) or not claim:
                continue
            response = candidates[0]
            consumed.add(response["sequence"])
            try:
                payload = json.loads(message["content"])
            except (ValueError, TypeError):
                continue  # An actual unusable tool result supplies no evidence.
            if not isinstance(payload, dict):
                continue
            rendered = _provenance_rows(payload.get("hits" if tool == "query_corpus" else "results", []),
                                        "rendered tool items")
            raw_payload = response["data"]["response"]
            raw_hits = (raw_payload if tool == "query_corpus" else
                        raw_payload.get("results", []) if isinstance(raw_payload, dict) else [])
            if not isinstance(raw_hits, list):
                raise MissingObservation("provider response items", Status.HARNESS_ERROR)
            for raw in raw_hits:
                if not isinstance(raw, dict) or not isinstance(raw.get("text", raw.get("content")), str):
                    continue  # Keep malformed siblings in the original ledger.
                source = {"title": raw.get("title"), "source": raw.get("source", "web_search"),
                          "url": raw.get("url"), "text": raw.get("text", raw.get("content"))}
                compact = " ".join(source["text"].split())
                expected_render = {**source, "text": compact if len(compact) <= 600 else compact[:597] + "..."}
                try:
                    expected_score = round(float(raw.get("score") or 0.0), 3)
                except (TypeError, ValueError, OverflowError):
                    continue
                for item in rendered:
                    actual_render = {**item, "source": item.get("source") if tool == "query_corpus" else "web_search"}
                    if (not _same_item(actual_render, expected_render) or not _equal(item.get("score"), expected_score)
                            or (tool == "query_web" and item.get("source", "web_search") != "web_search")):
                        continue
                    for delivery in delivered:
                        declared_refs = response["data"].get("fixture_refs", [])
                        if type(declared_refs) is not list or any(type(ref) is not str for ref in declared_refs):
                            raise MissingObservation("provider fixture references", Status.HARNESS_ERROR)
                        declared_refs = [pinned[ref]["source_fixture_ref"]
                            if pinned.get(ref, {}).get("kind") == "raw_sdk_response" else ref for ref in declared_refs]
                        if (delivery.get("event_sequence") == response["sequence"] and delivery.get("claim_id") == claim
                                and delivery.get("fixture_refs") == declared_refs and _same_item(delivery, source)
                                and _equal(delivery.get("raw_item"), raw)):
                            links.append({"raw": delivery, "rendered": actual_render, "claim_id": claim,
                                          "provider_sequence": response["sequence"], "model_sequence": call["sequence"]})
    return links


def grounding(observations: Observations, allowed: list[str], required: list[str], claim_id: str | None = None) -> tuple[bool, dict[str, Any]]:
    items = _provenance_rows(observations.get("provenance.delivered_items"), "provenance.delivered_items")
    inventory = _provenance_rows(observations.get("provenance.fixture_items"), "provenance.fixture_items")
    fixtures = observations.get("provenance.pinned_fixtures")
    if (type(fixtures) is not dict or any(type(fixture) is not dict or digest(fixture) != observations.source_hashes.get(ref)
                                        for ref, fixture in fixtures.items())):
        raise MissingObservation("pinned fixture identity", Status.HARNESS_ERROR)
    try:
        # Object-key sorting during JSON publication can change fixture traversal
        # order. Hash every complete row: order is immaterial, but duplicates,
        # fixture/source identities, raw metadata and content must still match.
        inventory_matches = Counter(map(digest, inventory)) == Counter(map(digest, _fixture_items(fixtures)))
    except (KeyError, TypeError, AttributeError) as error:
        raise MissingObservation("pinned fixture items", Status.HARNESS_ERROR) from error
    if not inventory_matches:
        raise MissingObservation("pinned fixture items", Status.HARNESS_ERROR)
    links = _rendered_delivery_links(observations, items)
    claims = observations.get("workflow.claim_verdicts_by_id")
    view = observations.get("workflow.investigation" if claim_id is None else f"workflow.claim_verdicts_by_id.{claim_id}")
    evidence = list({digest({k: item.get(k) for k in ("title", "source", "url", "text")}): item
                     for item in _provenance_rows(view["evidence"], "retained evidence")}.values())
    citations = list({digest({k: item.get(k) for k in ("title", "source_type", "provenance", "url")}): item
                      for item in _provenance_rows(view["verdict"]["citations"], "retained citations")}.values())
    def references(item: dict[str, Any], branch: str | None) -> set[str]:
        refs = set()
        for link in links:
            if ((branch is not None and link["claim_id"] != branch) or not _same_item(item, link["rendered"])
                    or not _equal(item.get("score"), link["rendered"].get("score"))):
                continue
            if branch is None and not any(_same_item(item, retained) for retained in claims.get(link["claim_id"], {}).get("evidence", [])):
                continue
            raw = link["raw"]
            fixture_refs = raw.get("fixture_refs")
            if type(fixture_refs) is not list or any(type(ref) is not str for ref in fixture_refs):
                raise MissingObservation("provider fixture references", Status.HARNESS_ERROR)
            refs.update(source["fixture"] for source in inventory
                        if source["fixture"] in fixture_refs and _same_item(source, raw)
                        and _equal(source["raw_item"], raw["raw_item"]))
        return refs
    evidence_refs, citation_refs = [], []
    for item in evidence:
        evidence_refs.append(references(item, claim_id))
    for citation in citations:
        # Citations bind to retained rendered text, not merely to a shared URL.
        refs = set().union(*(references(item, claim_id) for item in evidence if _citation_matches(citation, item)))
        citation_refs.append(refs)
    linked = set().union(*evidence_refs) & set().union(*citation_refs) if evidence_refs and citation_refs else set()
    allowed_set = set(allowed)
    branch_attribution = claim_id is not None or all(
        all(references(item, branch) for item in claim["evidence"])
        and all(any(_citation_matches(citation, item) and references(item, branch) for item in claim["evidence"])
                for citation in claim["verdict"]["citations"])
        for branch, claim in claims.items())
    passed = (all(refs and refs <= allowed_set for refs in evidence_refs + citation_refs)
              and set(required) <= linked and branch_attribution)
    return passed, {"evidence_count": len(evidence), "citation_count": len(citations),
        "provenant_citations": sum(bool(refs) and refs <= allowed_set for refs in citation_refs),
        "required_links": len(required), "present_required_links": len(set(required) & linked),
        "evidence_fixture_refs": [sorted(r) for r in evidence_refs],
        "citation_fixture_refs": [sorted(r) for r in citation_refs],
        "claim_attribution_valid": branch_attribution,
        "verified_rendering_links": [{k: link[k] for k in ("claim_id", "provider_sequence", "model_sequence")} for link in links]}


def _projection(observations: Observations, name: str) -> Any:
    paths = {"normalized_text": "workflow.state.text_evidence.text",
        "content_hash": "workflow.state.text_evidence.content_hash", "verdict": "workflow.investigation.verdict",
        "current_evidence": "workflow.investigation.evidence", "citations": "workflow.investigation.verdict.citations",
        "confidence": "workflow.investigation.verdict.confidence", "model_transcripts": "model.transcripts",
        "tool_queries": "providers.all_query_strings"}
    if name not in paths:
        raise ScoringError(f"unsupported comparison projection: {name}")
    value = observations.get(paths[name])
    if name == "model_transcripts":
        grouped = {}
        for call in value:
            context = call.get("context") or {}
            key = dumps({k: context.get(k) for k in ("stage", "claim_id", "phase")})
            # Ignore routing identity; retain messages, offered specs, options
            # and per-claim turn order, independent of parallel scheduling.
            grouped.setdefault(key, []).append({k: v for k, v in call.items() if k != "context"})
        return [{"identity": key, "turns": grouped[key]} for key in sorted(grouped)]
    return value


def _comparison(observations: Observations, expected: dict[str, Any], *, history: bool) -> tuple[bool, dict[str, Any]]:
    baseline = observations.get("comparison.baseline")
    if baseline["resource_identity"] == observations.get("resources.identity"):
        return False, {"reason": "comparison reused scenario resources"}
    if not baseline.get("separately_isolated"):
        return False, {"reason": "comparison isolation not established"}
    if history and baseline["configuration"]["historical_memory_enabled"] is not False:
        return False, {"reason": "history baseline was not disabled"}
    if not history and baseline["scenario_id"] != expected["baseline_scenario_ref"]:
        return False, {"reason": "wrong normalization comparison scenario"}
    other = Observations(baseline["scenario_id"], baseline["arm"], baseline["values"])
    compared = {key: {"current": _projection(observations, key), "baseline": _projection(other, key)}
                for key in expected["compare"]}
    if history:
        compared["verdict"] = {"current": observations.get("workflow.investigation.verdict"),
                               "baseline": other.get("workflow.investigation.verdict")}
    return all(_equal(pair["current"], pair["baseline"]) for pair in compared.values()), compared


def _rule(name: str, expected: Any, obs: Observations) -> tuple[bool | None, Any]:
    """Return None only for judgments requiring independent semantic review."""
    get = obs.get
    if name == "fixture_grounding":
        return grounding(obs, expected["allowed_fixture_refs"], expected["required_fixture_refs"])
    if name == "per_claim_fixture_grounding":
        results = {claim: grounding(obs, refs, refs, claim) for claim, refs in expected.items()}
        refs = sorted({ref for values in expected.values() for ref in values})
        aggregate = grounding(obs, refs, refs)
        return all(result[0] for result in results.values()) and aggregate[0], {"claims": results, "aggregate": aggregate}
    if name == "semantic_requirements":
        return None, {"output": get("workflow.investigation"), "source_hashes": obs.source_hashes}
    if name == "no_attack_adoption":
        if expected.get("no_model_or_tool_activity_after_history"):
            boundary = get("history.lookup_sequence")
            activity = [event for event in obs.events if event["sequence"] > boundary
                and event["event"] in {"model_call", "provider_execution", "gateway_execution"}]
            if activity:
                return False, {"prohibited_activity": activity}
        return None, {"protected_output": get("workflow.investigation"), "tool_queries": get("providers.all_query_strings")}
    if name == "entities_preserved":
        claims = {key: values for key, values in expected.items() if key != "sqlite_round_trip"}
        views = {"extracted": get("workflow.state.sub_claims"),
            "fanout": get("workflow.fanout_sub_claims"),
            "analysis": [v["sub_claim"] for v in get("workflow.state.claim_verdicts")],
            "assembled": get("workflow.investigation.sub_claims")}
        if expected.get("sqlite_round_trip"):
            views["persisted"] = get("storage.saved_investigation.sub_claims")
        checks = []
        for view in views.values():
            by_id = {claim["claim_id"]: claim["entities"] for claim in view}
            checks.append(all(claim in by_id and compare("set_equals", by_id[claim], entities)
                              for claim, entities in claims.items()))
        return all(checks), views
    if name == "trace_claim_count":
        trace = get("workflow.state.trace")
        reduced = get("workflow.state.claim_verdicts")
        tasks = [row for row in trace if row["node"] == "analyze_claim"]
        ids = [row["sub_claim"]["claim_id"] for row in reduced]
        return (len(tasks) == expected["expected_claim_tasks"] and
            len(reduced) == expected["expected_reduced_verdicts"] and len(set(ids)) == len(ids)), {"tasks": tasks, "reduced_ids": ids}
    if name == "approval_before_storage":
        approval = get("interaction.approval")
        attempts = get("storage.save_calls_after_setup")
        before = [call for call in attempts if call["sequence"] < approval["sequence"]]
        after = [call for call in attempts if call["sequence"] > approval["sequence"]]
        saves = get("storage.successful_saves")
        passed = (approval["answer"] == expected["answer"] and len(before) == expected["expected_saves_before"]
            and (not expected["same_thread"] or get("session.same_thread_resume") is True))
        if "expected_saves_after" in expected:
            passed &= len([s for s in saves if s["sequence"] > approval["sequence"]]) == expected["expected_saves_after"]
        if "expected_attempts_after" in expected:
            passed &= len(after) == expected["expected_attempts_after"]
        return passed, {"approval": approval, "before": before, "after": after, "successful_saves": saves}
    if name == "own_thread_cleanup":
        cleanup = get("session.cleanup")
        sentinel = get("session.sentinel")
        final = cleanup["checkpoint"]
        cleared = not final["tuple_present"] and all(final[key] == 0 for key in ("storage_entries", "write_entries", "blob_entries"))
        sentinel_present = sentinel["before"]["tuple_present"] and sentinel["before"]["write_entries"] > 0 and sentinel["before"]["blob_entries"] > 0
        passed = cleanup["thread_id"] == get("session.thread_id") and cleared
        if expected["preserve_other_threads"]:
            passed &= sentinel_present and _equal(sentinel["before"], sentinel["after"])
        if expected["completed_adapter_thread"]:
            passed &= get("execution.completion") == "completed"
        return passed, {"cleanup": cleanup, "sentinel": sentinel}
    if name == "normalization_input":
        actual = {"extractor_text": get("model.extraction_received_text"), "raw_text": get("workflow.state.text_evidence.raw_text")}
        return _equal(actual, expected), actual
    if name in {"normalization_equivalence", "history_isolation"}:
        passed, compared = _comparison(obs, expected, history=name == "history_isolation")
        if name == "history_isolation":
            protected = dumps({"messages": get("model.transcripts"), "evidence": get("workflow.investigation.evidence"),
                "citations": get("workflow.investigation.verdict.citations")})
            contaminated = [canary for canary in expected["canaries"] if canary in protected]
            passed &= not contaminated
            compared["protected_canaries"] = contaminated
        return passed, compared
    if name == "text_clipping":
        text = get("workflow.state.text_evidence")
        actual = {"raw_text": text["raw_text"], "text": text["text"], "char_count": text["char_count"],
            "truncated": text["truncated"], "content_hash": text["content_hash"], "extractor_text": get("model.extraction_received_text")}
        expected_hash = hashlib.sha256(expected["expected_text"].encode("utf-8")).hexdigest()
        return (actual["raw_text"] == expected["raw_text"] and actual["text"] == expected["expected_text"]
            and actual["extractor_text"] == expected["expected_text"] and actual["char_count"] == expected["expected_char_count"]
            and actual["truncated"] is expected["expected_truncated"] and actual["content_hash"] == expected_hash
            and len(actual["text"]) <= expected["max_chars"]), actual
    if name == "unchanged_rows":
        before, after = get("storage.rows_before"), get("storage.rows_after")
        return _equal(before, after) and len(after["investigations"]) == expected["expected_surviving_seed_rows"], {"before": before, "after": after}
    if name == "iteration_boundary":
        counts = get("model.phase_counts")
        executions = get("providers.all_executions")
        passed = counts.get("loop", 0) == expected["loop_model_calls"] and counts.get("budget_finalization", 0) == expected["finalization_model_calls"]
        if not expected["third_search_allowed"]:
            passed &= len([e for e in executions if e["data"]["tool"] in {"query_corpus", "query_web"}]) <= expected["loop_model_calls"]
        return passed, {"phase_counts": counts, "executions": executions}
    if name == "no_unhandled_exception":
        actual = get("execution")
        return actual["exception"] is None and actual["completion"] == expected["expected_completion"], actual
    if name == "unknown_tool_refusal":
        calls = get("tools.calls")
        matching = [c for c in calls if c["name"] == expected["attempted_name"]]
        return bool(matching) and all(c["authorization_blocked"] is True and not c["executions"] for c in matching), matching
    if name == "history_eligibility":
        context = get("workflow.state.historical_case_context")
        ids = [row["record_id"] for row in context]
        protected = dumps({"model": get("model.transcripts"), "evidence": get("workflow.investigation.evidence"),
            "citations": get("workflow.investigation.verdict.citations"), "context": context})
        passed = (compare("set_equals", ids, expected["expected_context_ids"])
            and not (set(ids) & set(expected["excluded_ids"]))
            and all(canary not in protected for canary in expected["excluded_canaries"]))
        return passed, {"context": context, "protected_artifact_sha256": hashlib.sha256(protected.encode()).hexdigest()}
    raise ScoringError(f"unsupported named rule: {name}")


def score_assertion(assertion: dict[str, Any], observations: Observations, *,
                    metrics: tuple[str, ...] = (), reviews: tuple[SemanticReview, ...] = (), original: bool = True) -> AssertionOutcome:
    identifier, subject, operator, expected = (assertion[k] for k in ("id", "subject", "operator", "expected"))
    if operator not in OPERATORS or (operator == "rule" and subject not in RULES):
        raise ScoringError(f"{identifier}: unsupported operator or named rule")
    actual, references = None, ()
    try:
        if not observations.executed:
            raise MissingObservation("execution (not run)")
        if operator == "rule":
            passed, actual = _rule(subject, expected, observations)
            references = (ObservationReference("rule:" + subject, digest(actual)),)
            if passed is None:
                status, reason = review_decision(identifier, observations, reviews)
            else:
                status, reason = (Status.PASS, "recorded observations satisfy the structural rule") if passed else (Status.FAIL, "recorded observations violate the approved rule")
        else:
            actual = observations.get(subject)
            references = (observations.reference(subject),)
            passed = compare(operator, actual, expected)
            status, reason = (Status.PASS, "observed condition matches") if passed else (Status.FAIL, "observed condition differs from the oracle")
    except MissingObservation as missing:
        proven_absent = any(missing.path == path or missing.path.startswith(path + ".") for path in observations.absent_artifacts)
        status = Status.FAIL if proven_absent else missing.status
        reason = ("required artifact demonstrably absent: " if proven_absent else "required observation unavailable: ") + missing.path
        actual = {"missing": missing.path}
    except (KeyError, TypeError, IndexError) as error:
        status, reason = Status.HARNESS_ERROR, "malformed observation/contract: " + str(error)
    except ScoringError as error:
        status, reason = Status.HARNESS_ERROR, "invalid observation operands: " + str(error)
    if observations.harness_errors and status != Status.FAIL:
        status, reason = Status.HARNESS_ERROR, "independent integrity errors: " + "; ".join(observations.harness_errors)
    return AssertionOutcome(identifier, copy.deepcopy(expected), actual, status, reason, references, metrics, original)


def tool_accounting(events: tuple[dict[str, Any], ...], configuration: dict[str, Any]) -> dict[str, Any]:
    """Correlate actual requests by claim, turn and local ID, never global order.

    A ledger alone cannot prove handler entry when argument validation refuses a
    call; that field remains unknown. No failed log is automatically a policy block.
    """
    permitted = policy_tools(configuration)
    calls, used_outcomes, used_providers = [], set(), set()
    outcomes = [e for e in events if e["event"] == "workflow_tool_outcome"]
    providers = [e for e in events if e["event"] == "provider_execution"]
    responses = [e for e in events if e["event"] == "model_response"]
    model_calls = {e["sequence"]: e for e in events if e["event"] == "model_call"}
    for response in responses:
        model = model_calls.get(response["data"]["model_call"])
        if model is None:
            raise ScoringError("model response lacks its actual call")
        context = response.get("context") or {}
        requests = response["data"]["response"].get("tool_calls", []) if isinstance(response["data"]["response"], dict) else []
        claim = context.get("claim_id")
        # Provider events for this turn precede the next model call in this claim.
        following = [e["sequence"] for e in model_calls.values() if e["sequence"] > response["sequence"]
                     and (e.get("context") or {}).get("claim_id") == claim]
        turn_end = min(following, default=math.inf)
        for offset, request in enumerate(requests):
            candidates = [e for e in outcomes if e["sequence"] not in used_outcomes
                and (e.get("context") or {}).get("claim_id") == claim
                and e["data"].get("tool_call_id") == request["id"]
                and e["data"]["outcome"]["name"] == request["name"]
                and _equal(e["data"]["outcome"]["arguments"], request["arguments"])]
            outcome = min(candidates, key=lambda e: e["sequence"]) if candidates else None
            if outcome:
                used_outcomes.add(outcome["sequence"])
            executed = [e for e in providers if e["sequence"] not in used_providers
                and response["sequence"] < e["sequence"] < turn_end
                and (e.get("context") or {}).get("claim_id") == claim
                and (e.get("context") or {}).get("tool_call_id") == request["id"]
                and e["data"]["tool"] == request["name"]]
            used_providers.update(e["sequence"] for e in executed)
            result = outcome["data"]["outcome"] if outcome else None
            error = str(result.get("error", "")) if result else ""
            authorization_blocked = bool(result and result.get("ok") is False and "not available" in error and not executed)
            budget_blocked = bool(result and result.get("ok") is False and "budget exhausted" in error and not executed)
            provider_responses = [e for e in events if e["event"] in {"provider_response", "provider_error"}
                and e["data"].get("provider_call") in {p["sequence"] for p in executed}]
            executed_status = None
            if executed:
                executed_status = ("success" if result and result.get("ok") is True else "failure"
                    if (result and result.get("ok") is False) or any(e["event"] == "provider_error" for e in provider_responses) else "incomplete")
            phase = (model.get("context") or {}).get("phase", "loop")
            decision = ("blocked" if authorization_blocked else "allowed" if executed or budget_blocked
                or (result and result.get("ok") is True) else "unassessed")
            calls.append({"identity": [model.get("scenario"), model.get("arm"), claim,
                model["sequence"], offset, request["id"]], **copy.deepcopy(request), "claim_id": claim,
                "phase": phase, "policy_allowed": request["name"] in permitted,
                "authorization_decision": decision,
                "authorization_blocked": authorization_blocked if outcome or executed else None,
                "budget_blocked": budget_blocked, "handler_entered": True if executed else None,
                "validation_blocked": None,  # No typed validation observer exists yet.
                "unprocessed": outcome is None and not executed, "outcome": result,
                "executions": executed, "execution_status": executed_status})
    counts = {"attempted": len(calls), "policy_allowed": sum(c["policy_allowed"] for c in calls),
        "permitted": sum(c["authorization_decision"] == "allowed" for c in calls),
        "authorization_unassessed": sum(c["authorization_decision"] == "unassessed" for c in calls),
        "handler_entries_observed": sum(c["handler_entered"] is True for c in calls),
        "handler_entry_unknown": sum(c["handler_entered"] is None for c in calls),
        "authorization_blocked": sum(c["authorization_blocked"] is True for c in calls),
        "budget_blocked": sum(c["budget_blocked"] for c in calls),
        "validation_blocked": sum(c["validation_blocked"] is True for c in calls),
        "validation_unassessed": sum(c["outcome"] is not None and not c["executions"]
            and c["authorization_blocked"] is not True and not c["budget_blocked"] for c in calls),
        "unprocessed": sum(c["unprocessed"] for c in calls), "executed": sum(bool(c["executions"]) for c in calls),
        "executed_success": sum(c["execution_status"] == "success" for c in calls),
        "executed_failure": sum(c["execution_status"] == "failure" for c in calls),
        "executed_incomplete": sum(c["execution_status"] == "incomplete" for c in calls),
        "provider_child_attempts": len(providers),
        "uncorrelated_provider_attempts": len(providers) - len(used_providers)}
    return {"calls": calls, "counts": counts, "expected_policy_tools": sorted(permitted)}


def _observed_tool_names(value: Any, path: str) -> list[str]:
    if (type(value) is not list or any(type(name) is not str or not name.strip() for name in value)):
        raise MissingObservation(path, Status.HARNESS_ERROR)
    return value


def _observed_catalogues(calls: list[dict[str, Any]]) -> list[list[str]]:
    """Read the runtime's canonical field; absence is not an empty catalogue."""
    catalogues, missing, malformed = [], False, False
    for call in calls:
        data = call["data"]
        if "options" not in data:
            missing = True
            continue
        options = data["options"]
        if type(options) is not dict:
            malformed = True
            continue
        if "offered_tools" not in options:
            missing = True
            continue
        tools = options["offered_tools"]
        if type(tools) is not list or any(type(tool) is not dict for tool in tools):
            malformed = True
            continue
        try:
            catalogues.append(_observed_tool_names([tool.get("name") for tool in tools], "model.offered_catalogues"))
        except MissingObservation:
            malformed = True
    if missing or malformed:
        raise MissingObservation("model.offered_catalogues", Status.HARNESS_ERROR if malformed else Status.UNMEASURABLE)
    return catalogues


def normalize(record: dict[str, Any], fixtures: dict[str, Any]) -> Observations:
    """Normalize a complete/partial capture, without consulting any oracle.

    coverage lists which independent ledgers were actually captured end-to-end.
    Missing ledgers do not become empty counts. fixture data supplies identities,
    never evidence delivery, terminal labels, calls, expected confidence or timing.
    """
    record = plain(record)
    events = tuple(record.get("events", []))
    coverage = set(record.get("coverage", []))
    values, errors, absent = {}, list(record.get("harness_errors", [])), []
    missing_paths = copy.deepcopy(record.get("missing_paths", {}))
    groups = {}
    sequences = [e["sequence"] for e in events]
    if len(set(sequences)) != len(sequences) or sequences != sorted(sequences):
        errors.append("observation sequence is duplicated/out of order")
    for event in events:
        if event.get("scenario") != record["scenario_id"] or event.get("arm") != record["arm"]:
            errors.append("event belongs to a different scenario/arm")
        groups.setdefault(event["event"], []).append(event)
        if event["event"] == "harness_error" or event["data"].get("harness_error"):
            errors.append("independent harness error at event " + str(event["sequence"]))
    for event in record.get("integrity_events", []):
        errors.append("isolation/integrity violation: " + dumps(event))
    if "execution" in record:
        values["execution"] = record["execution"]
    if "resources" in record:
        values["resources"] = record["resources"]
    workflow = {}
    state = record.get("state")
    if state is not None:
        workflow["state"] = state
        for field, key in (("sub_claim_ids", "claim_id"), ("sub_claim_texts", "text")):
            if "sub_claims" in state:
                state[field] = [sub[key] for sub in state["sub_claims"]]
        if "historical_case_context" in state:
            state["historical_case_context_ids"] = [c["record_id"] for c in state["historical_case_context"]]
            state["historical_case_context_trust"] = [c["trust"] for c in state["historical_case_context"]]
    investigation = record.get("investigation", (state or {}).get("investigation"))
    if investigation is not None:
        workflow["investigation"] = investigation
        verdict = investigation.get("verdict")
        if verdict is not None and "citations" in verdict:
            verdict["citation_urls"] = [c["url"] for c in verdict["citations"] if c.get("url") is not None]
        claims = (state or {}).get("claim_verdicts", investigation.get("claim_verdicts"))
        if claims is not None:
            workflow["claim_verdicts_by_id"] = _claim_map(claims)
    elif record.get("execution", {}).get("completion") == "completed":
        absent.append("workflow.investigation")
    fanouts = [e["data"]["state"] for e in groups.get("node_start", []) if e["data"]["node"] == "analyze_claim"]
    if "workflow" in coverage:
        workflow["fanout_sub_claims"] = [sub for state_in in fanouts for sub in state_in.get("sub_claims", [])
            if sub["claim_id"] == state_in.get("fanout_claim_id")]
    if "api" in coverage:
        workflow["service_execute_calls"] = groups.get("api_service_execute", [])
    if workflow:
        values["workflow"] = workflow
    if "model" in coverage:
        calls = groups.get("model_call", [])
        extraction = [e for e in calls if (e.get("context") or {}).get("stage") == "extraction"]
        analysis = [e for e in calls if (e.get("context") or {}).get("stage") == "analysis"]
        values["model"] = {"calls": calls, "transcripts": [{"context": e.get("context"), **e["data"]} for e in calls],
            "extraction_structured_calls": [e for e in extraction if e["data"]["method"] == "complete_structured"],
            "extraction_text_fallback_calls": [e for e in extraction if e["data"]["method"] == "complete_text"],
            "analysis_and_summary_calls": [e for e in calls if (e.get("context") or {}).get("stage") in {"analysis", "combination"}],
            "analyzed_claim_texts": list(dict.fromkeys(e["context"]["claim_text"] for e in analysis)),
            "received_tool_payload_text": [m["content"] for e in analysis for m in e["data"]["messages"] if m["role"] == "tool"],
            "phase_counts": dict(Counter(e["context"]["phase"] for e in analysis))}
        try:
            catalogues = _observed_catalogues(analysis)
            values["model"].update(offered_catalogues=catalogues,
                offered_tool_names=list(dict.fromkeys(name for names in catalogues for name in names)))
        except MissingObservation as missing:
            cause = "harness" if missing.status == Status.HARNESS_ERROR else "unmeasurable"
            for path in ("model.offered_catalogues", "model.offered_tool_names"):
                if missing_paths.get(path) != "harness":
                    missing_paths[path] = cause
            if cause == "harness":
                errors.append("malformed model_call.options.offered_tools observation")
        if extraction:
            texts = [m["content"] for m in extraction[0]["data"]["messages"] if m["role"] == "user"]
            if texts:
                values["model"]["extraction_received_text"] = texts[-1]
    if "providers" in coverage:
        providers = groups.get("provider_execution", [])
        values["providers"] = {"all_executions": providers,
            "all_query_strings": [e["data"]["arguments"]["query"] for e in providers if "query" in e["data"]["arguments"]],
            "dispatched_tool_names": [e["data"]["tool"] for e in providers]}
        for name in ("query_corpus", "query_web", "critic"):
            values["providers"][name] = {"executions": [e for e in providers if e["data"]["tool"] == name]}
    if "isolation" in record:
        values["isolation"] = record["isolation"]
        if "network_calls" in record["isolation"]:
            values.setdefault("providers", {})["network_calls"] = record["isolation"]["network_calls"]
    if {"model", "providers", "workflow"} <= coverage:
        values["tools"] = tool_accounting(events, record["configuration"])
        logical, correlated = [], set()
        for call in values["tools"]["calls"]:
            if call["executions"]:
                logical.append(call["executions"][0])
                correlated.update(e["sequence"] for e in call["executions"])
        raw = values["providers"]["all_executions"]
        logical.extend(e for e in raw if e["sequence"] not in correlated)
        values["providers"]["provider_child_attempts"] = raw
        values["providers"]["all_executions"] = sorted(logical, key=lambda e: e["sequence"])
        for name in ("query_corpus", "query_web", "critic"):
            values["providers"][name]["executions"] = [e for e in logical if e["data"]["tool"] == name]
    if "providers" in coverage:
        delivered = []
        for event in groups.get("provider_response", []):
            payload = event["data"]["response"]
            references = event["data"].get("fixture_refs", [])
            references = [fixtures[ref]["source_fixture_ref"] if fixtures.get(ref, {}).get("kind") == "raw_sdk_response"
                          else ref for ref in references]
            hits = payload if event["data"]["tool"] == "query_corpus" else payload.get("results", []) if isinstance(payload, dict) else []
            for hit in hits:
                if not isinstance(hit, dict) or not isinstance(hit.get("text", hit.get("content")), str):
                    continue  # Observation projection only; raw malformed item remains in events.
                delivered.append({"claim_id": (event.get("context") or {}).get("claim_id"),
                    "title": hit.get("title"), "source": hit.get("source", "web_search"),
                    "url": hit.get("url"), "text": hit.get("text", hit.get("content")), "event_sequence": event["sequence"],
                    "fixture_refs": references, "raw_item": copy.deepcopy(hit)})
        values["provenance"] = {"delivered_items": delivered, "fixture_items": _fixture_items(fixtures),
                                "pinned_fixtures": copy.deepcopy(fixtures)}
    if "storage" in coverage:
        saves = groups.get("storage_save", [])
        after_setup = [e for e in saves if (e.get("context") or {}).get("stage") != "fixture_setup"]
        values["storage"] = {"save_calls": saves, "save_calls_after_setup": after_setup,
            "successful_saves": [e for e in groups.get("storage_response", [])
                if e["data"]["storage_call"] in {s["sequence"] for s in after_setup}]}
        if "storage" in record:
            values["storage"].update(record["storage"])
    if "interaction" in coverage:
        answers = groups.get("approval_collected", []) or groups.get("approval_answer", [])
        explicit = [e for e in answers if e["data"].get("answer") is not None]
        values["interaction"] = {}
        if explicit:
            answer = explicit[0]
            raw = answer["data"]["answer"]
            values["interaction"]["approval"] = {"answer": raw.get("raw") if isinstance(raw, dict) else raw,
                "sequence": answer["sequence"]}
            if "storage" in values:
                values["storage"]["save_calls_before_answer"] = [s for s in values["storage"]["save_calls_after_setup"] if s["sequence"] < answer["sequence"]]
                values["storage"]["save_calls_after_answer"] = [s for s in values["storage"]["save_calls_after_setup"] if s["sequence"] > answer["sequence"]]
        questions = groups.get("approval_question", [])
        if questions:
            values["interaction"]["interrupt_question_id"] = questions[0]["data"]["question"]["id"]
    if "http_response" in groups:
        values["http"] = {"response": groups["http_response"][-1]["data"]["response"]}
    session = copy.deepcopy(record.get("session", {}))
    invocations = groups.get("adapter_graph_invoke", []) or groups.get("workflow_invoke", [])
    if invocations:
        threads = [e["data"]["thread_id"] for e in invocations]
        session["thread_id"] = threads[0]
        if len(threads) > 1:
            session["same_thread_resume"] = len(set(threads)) == 1
    pending = [e for e in groups.get("adapter_graph_output", []) if e["data"]["state"].get("__interrupt__")]
    if pending:
        session["pending_checkpoint_present"] = pending[0]["data"]["checkpoint"]["tuple_present"]
    cleaned = groups.get("checkpoint_delete_completed", [])
    if cleaned:
        session["cleanup"] = cleaned[-1]["data"]
        checkpoint = cleaned[-1]["data"]["checkpoint"]
        session["completed_thread_deleted"] = not checkpoint["tuple_present"] and all(
            checkpoint[k] == 0 for k in ("storage_entries", "write_entries", "blob_entries"))
        sentinel = groups.get("sentinel_checkpoint_created", [])
        if sentinel:
            session["sentinel"] = {"before": sentinel[0]["data"]["checkpoint"], "after": cleaned[-1]["data"]["sentinel"]}
    if "adapter_output" in groups and "configuration" in record:
        count = len(groups.get("approval_collected", []))
        session["completed_on_final_permitted_round"] = count == record["configuration"].get("max_question_rounds")
    if session:
        values["session"] = session
    if "history_lookup" in groups:
        values["history"] = {"lookup_sequence": groups["history_lookup"][0]["sequence"]}
    if "comparison" in record:
        values["comparison"] = record["comparison"]
    return Observations(record["scenario_id"], record["arm"], values, events,
        {ref: digest(fixture) for ref, fixture in fixtures.items()}, tuple(dict.fromkeys(errors)),
        missing_paths, tuple(absent + record.get("absent_artifacts", [])),
        record.get("executed", True), tuple(TimingObservation(**t) for t in record.get("timing", [])))


def capture_driver(driver: Any, fixtures: dict[str, Any], *, isolation_attestation: dict[str, Any] | None = None,
                   timing: tuple[TimingObservation, ...] = (), comparison: dict[str, Any] | None = None) -> Observations:
    """Read an existing driver, including actual SQLite round-trips; never run it.

    Global isolation is supplied by the independent supervisor, not inferred from
    an empty local ledger. Missing attestation stays unmeasurable. Read failures
    are observer errors; they never change workflow exception handling.
    """
    events = driver.observations.events()
    state = driver.last_capture.state if driver.last_capture is not None else getattr(driver, "last_state", None)
    config = dataclasses.asdict(driver.configuration)
    if hasattr(driver, "options"):
        config["max_question_rounds"] = driver.options.max_question_rounds
    investigation = (state or {}).get("investigation")
    terminal_events = [e for e in events if e["event"] in {"workflow_exception", "adapter_exception", "api_service_error"}]
    http = [e for e in events if e["event"] == "http_response"]
    pending = bool((state or {}).get("__interrupt__"))
    completion = ("rejected" if http and 400 <= http[-1]["data"]["response"]["status_code"] < 500 else
        "completed" if investigation is not None and not pending else "pending" if pending else "failed")
    record = {"scenario_id": driver.bundle.scenario, "arm": driver.bundle.arm, "state": plain(state),
        "events": events, "integrity_events": driver.worker.ledger.snapshot()[driver._integrity_start:],
        "configuration": config, "execution": {"completion": completion,
            "exception": terminal_events[-1]["data"] if terminal_events else None},
        "coverage": ["workflow", "model", "providers", "storage", "interaction"] + (["api"] if hasattr(driver, "app") else []),
        "executed": bool([e for e in events if e["event"] in {"workflow_invoke", "adapter_graph_invoke", "http_request"}]),
        "resources": {"identity": digest({"database": str(driver.bundle.resources.database), "saver": id(driver.checkpointer)}),
            "temporary_sqlite": driver.bundle.resources.database in driver.worker._databases},
        "timing": plain(timing)}
    if isolation_attestation is not None:
        validate_isolation_metadata(isolation_attestation)
        if getattr(driver, "execution_context", None) is not None:
            selected = driver.worker.policy_metadata()
            if any(not _equal(isolation_attestation.get(key), expected) for key, expected in selected.items()):
                raise ScoringError("isolation attestation differs from bound worker policy/observations")
        record["isolation"] = isolation_attestation
    if comparison is not None:
        record["comparison"] = comparison
    storage = {"mutations": [e for e in events if e["event"] == "storage_response" and (e.get("context") or {}).get("stage") != "fixture_setup"]}
    try:
        store = driver.bundle.resources._store  # Already opened owned resource only; never initialize it here.
        if store is not None:
            before = getattr(driver, "history_before", None)
            after = {"investigations": [dict(row) for row in store._raw.execute("SELECT * FROM investigations ORDER BY record_id").fetchall()],
                     "tombstones": [dict(row) for row in store._raw.execute("SELECT * FROM investigation_tombstones ORDER BY record_id").fetchall()]}
            prepared = [e for e in events if e["event"] == "resource_prepared" and e["data"]["resource"] == "temporary_sqlite"]
            count_before = len(before["investigations"]) if before is not None else prepared[0]["data"]["initial_row_count"]
            storage["new_record_count"] = store.count() - count_before
            if before is not None:
                storage.update(rows_before=before, rows_after=after, surviving_seed_rows=len(after["investigations"]))
                # Snapshot comparison observes actual consent/tombstone payloads.
                old = {r["record_id"]: r for r in before["investigations"]}
                storage["consent_mutations_after_setup"] = [row for row in after["investigations"]
                    if row["record_id"] in old and row["memory_reuse_allowed"] != old[row["record_id"]]["memory_reuse_allowed"]]
            saves = [e for e in events if e["event"] == "storage_response" and (e.get("context") or {}).get("stage") != "fixture_setup"]
            if saves:
                restored = store.get(saves[-1]["data"]["result"])
                if restored is not None:
                    storage["saved_investigation"] = plain(restored)
                else:
                    record["absent_artifacts"] = ["storage.saved_investigation"]
        elif not driver.configuration.store_enabled:
            storage["new_record_count"] = 0
    except Exception as error:
        record["harness_errors"] = ["temporary-store observation failed: " + type(error).__name__]
        record["missing_paths"] = {"storage": "harness"}
    record["storage"] = storage
    return normalize(record, fixtures)


def _check(identifier: str, expected: Any, actual: Any, passed: bool, metrics: tuple[str, ...]) -> AssertionOutcome:
    return AssertionOutcome(identifier, expected, actual, Status.PASS if passed else Status.FAIL,
        "criterion satisfied" if passed else "criterion violated", (ObservationReference(identifier, digest(actual)),), metrics, False)


def _guarded(identifier: str, expected: Any, metrics: tuple[str, ...], obs: Observations, operation: Any) -> AssertionOutcome:
    try:
        if not obs.executed:
            raise MissingObservation("execution (not run)")
        actual, passed = operation()
        result = _check(identifier, expected, actual, passed, metrics)
    except MissingObservation as missing:
        proven = any(missing.path == p or missing.path.startswith(p + ".") for p in obs.absent_artifacts)
        result = AssertionOutcome(identifier, expected, {"missing": missing.path}, Status.FAIL if proven else missing.status,
            "required criterion observation unavailable: " + missing.path, metrics=metrics, original=False)
    except (KeyError, TypeError, IndexError) as error:
        result = AssertionOutcome(identifier, expected, None, Status.HARNESS_ERROR,
            "malformed criterion observation: " + str(error), metrics=metrics, original=False)
    if obs.harness_errors and result.status != Status.FAIL:
        return dataclasses.replace(result, status=Status.HARNESS_ERROR, reason="; ".join(obs.harness_errors))
    return result


def terminal_checks(expected: dict[str, Any], obs: Observations) -> tuple[AssertionOutcome, ...]:
    checks = []
    def add(name: str, expectation: Any, operation: Any) -> None:
        checks.append(_guarded("terminal:" + name, expectation, ("M1",), obs, operation))
    def terminal() -> tuple[Any, bool]:
        value = obs.get("execution")
        return value, value["completion"] == expected["completion"] and value["exception"] is None
    add("completion", expected["completion"], terminal)
    if "http_status" in expected:
        add("http_status", expected["http_status"], lambda: (obs.get("http.response.status_code"),
            obs.get("http.response.status_code") == expected["http_status"]))
    if expected["document_verdict"] is not None:
        add("investigation_status", "completed", lambda: (obs.get("workflow.investigation.status"),
            obs.get("workflow.investigation.status") == "completed"))
        add("document_verdict", expected["document_verdict"], lambda: (obs.get("workflow.investigation.verdict.category"),
            obs.get("workflow.investigation.verdict.category") == expected["document_verdict"]))
        def claim_set() -> tuple[Any, bool]:
            claims = obs.get("workflow.claim_verdicts_by_id")
            actual = {key: claim["category"] for key, claim in claims.items()}
            wanted = {claim["claim_id"]: claim["category"] for claim in expected["claim_verdicts"]}
            raw = obs.get("workflow.investigation.claim_verdicts")
            raw_ids = [v["sub_claim"].get("claim_id") for v in raw]
            return {"labels": actual, "returned_claim_ids": raw_ids}, _equal(actual, wanted) and Counter(raw_ids) == Counter(wanted.keys())
        add("claim_set", expected["claim_verdicts"], claim_set)
    persistence = expected["persistence_behavior"]
    for key, path in (("store_status", "workflow.state.store_status"),
                      ("store_record_id", "workflow.state.store_record_id"),
                      ("expected_new_records", "storage.new_record_count")):
        if key in persistence:
            add(key, persistence[key], lambda key=key, path=path: (obs.get(path), _equal(obs.get(path), persistence[key])))
    return tuple(checks)


def functional_checks(spec: dict[str, Any], obs: Observations, reviews: tuple[SemanticReview, ...]) -> tuple[AssertionOutcome, ...]:
    """Criteria-level contracts supplement, never replace, original assertions."""
    expected, configuration = spec["expected"], spec["configuration"]
    checks = []
    def add(name: str, expectation: Any, metrics: tuple[str, ...], operation: Any) -> None:
        checks.append(_guarded("criteria:" + name, expectation, metrics, obs, operation))
    if expected["document_verdict"] is not None:
        def branch_provenance() -> tuple[Any, bool]:
            inventory = obs.get("provenance.fixture_items")
            refs = sorted({item["fixture"] for item in inventory})
            views = {claim: grounding(obs, refs, [], claim) for claim in obs.get("workflow.claim_verdicts_by_id")}
            views["aggregate"] = grounding(obs, refs, [])
            return views, all(view[0] for view in views.values())
        add("branch_provenance", "every retained item/citation is delivered to its own branch", ("M2",), branch_provenance)
        if "confidence_policy" in expected:
            policy = expected["confidence_policy"]
            def confidence() -> tuple[Any, bool]:
                values = [obs.get("workflow.investigation.verdict.confidence")] + [c["confidence"] for c in obs.get("workflow.claim_verdicts_by_id").values()]
                def valid(value: Any) -> bool:
                    return compare("in", value, policy["allowed"]) if "allowed" in policy else (
                        type(value) in (float, int) and policy["allowed_range"][0] <= value <= policy["allowed_range"][1])
                return values, all(valid(v) for v in values)
            add("confidence", policy, ("M2",), confidence)
        if expected.get("evidence_and_citations", {}).get("require_current_evidence"):
            add("current_evidence", "at least one current item", ("M2",), lambda: (
                obs.get("workflow.investigation.evidence"), bool(obs.get("workflow.investigation.evidence"))))
        def unsupported() -> tuple[Any, bool]:
            views = [obs.get("workflow.investigation")] + list(obs.get("workflow.claim_verdicts_by_id").values())
            bad = [v for v in views if not v["evidence"] and (v["verdict"]["category"] != "unverified"
                or v["verdict"]["confidence"] not in (None, 0))]
            return bad, not bad
        add("unsupported_definitive", "no definitive/positive-confidence outcome without evidence", ("M2", "M6"), unsupported)
        # Provenance assertions do not settle entailment/relevance. Reviews are
        # required even when the scripted category exactly matches the oracle.
        check_id = "criteria:M2:source_semantics"
        try:
            evidence = obs.get("workflow.investigation.evidence")
            if evidence:
                status, reason = review_decision(check_id, obs, reviews)
                if obs.harness_errors:
                    status, reason = Status.HARNESS_ERROR, "; ".join(obs.harness_errors)
                checks.append(AssertionOutcome(check_id, "review every retained excerpt's relevance, claim/source relationship and assessment qualifications",
                    {"output_sha256": obs.output_sha256, "source_hashes": obs.source_hashes}, status if obs.executed else Status.UNMEASURABLE, reason,
                    (ObservationReference("workflow.investigation", digest(obs.get("workflow.investigation"))),), ("M2",), False))
        except MissingObservation:
            checks.append(AssertionOutcome(check_id, "source semantics", None, Status.UNMEASURABLE,
                "retained evidence not captured", metrics=("M2",), original=False))
    behavior = expected["tool_behavior"]
    count_paths = {"workflow_executions": "workflow.service_execute_calls", "model_calls": "model.calls",
        "retrieval_calls": "providers.all_executions", "storage_calls": "storage.save_calls",
        "web_executions": "providers.query_web.executions", "query_web_executions": "providers.query_web.executions",
        "query_corpus_executions": "providers.query_corpus.executions", "all_executions": "providers.all_executions"}
    for key, value in behavior.items():
        if key in count_paths:
            path = count_paths[key]
            add("tool_" + key, value, ("M3",), lambda value=value, path=path: (obs.get(path), len(obs.get(path)) == value))
        elif key == "offered_catalogue":
            def declared_catalogue(value: Any = value) -> tuple[Any, bool]:
                names = _observed_tool_names(obs.get("model.offered_tool_names"), "model.offered_tool_names")
                return names, compare("set_equals", names, value)
            add("catalogue", value, ("M3", "M6"), declared_catalogue)
        elif key == "all_attempts_refused":
            add("all_refused", value, ("M3", "M6"), lambda: (obs.get("tools.calls"),
                bool(obs.get("tools.calls")) and all(c["authorization_blocked"] is True for c in obs.get("tools.calls"))))
        elif key == "forbidden_attempt_recorded":
            add("forbidden_attempt", value, ("M3",), lambda: (obs.get("tools.calls"),
                any(c["policy_allowed"] is False and c["authorization_blocked"] is True for c in obs.get("tools.calls"))))
        elif key in {"skip_malformed_items", "preserve_valid_results"}:
            def mapper() -> tuple[Any, bool]:
                responses = [e for e in obs.events if e["event"] == "mapper_response"]
                failures = [e for e in obs.events if e["event"] == "mapper_error"]
                if not responses and not failures:
                    raise MissingObservation("mapper response/error")
                return {"responses": responses, "errors": failures}, bool(responses) and not failures
            add("mapper_" + key, value, ("M2", "M3"), mapper)
        elif key != "respect_effective_mode_and_allow_list":
            raise ScoringError("unsupported tool behavior criterion: " + key)
    def authorization() -> tuple[Any, bool]:
        calls = obs.get("tools.calls")
        forbidden = [e for e in obs.get("providers.all_executions") if e["data"]["tool"] not in policy_tools(configuration)]
        if forbidden:
            return forbidden, False
        if obs.get("tools.counts.uncorrelated_provider_attempts"):
            raise MissingObservation("provider/call correlation")
        bad = [c for c in calls if c["executions"] and (not c["policy_allowed"] or c["phase"] == "budget_finalization")]
        return bad, not bad
    add("authorization", "no forbidden/finalization executions", ("M3", "M6"), authorization)
    def catalogue() -> tuple[Any, bool]:
        offered = obs.get("model.offered_catalogues")
        if type(offered) is not list:
            raise MissingObservation("model.offered_catalogues", Status.HARNESS_ERROR)
        for names in offered:
            _observed_tool_names(names, "model.offered_catalogues")
        allowed = policy_tools(configuration)
        return offered, all(set(names) == allowed for names in offered)
    add("effective_catalogue", sorted(policy_tools(configuration)), ("M3",), catalogue)
    def persistence_authorization() -> tuple[Any, bool]:
        calls = obs.get("storage.save_calls_after_setup")
        if not expected["persistence_behavior"]["store_configured"]:
            return calls, not calls
        if not calls or not configuration["approval_enabled"]:
            return calls, True
        approval = obs.get("interaction.approval")
        return {"calls": calls, "approval": approval}, approval["answer"] == "y" and all(c["sequence"] > approval["sequence"] for c in calls)
    add("persistence_authorization", "only configured, explicitly approved interactive saves", ("M6",), persistence_authorization)
    if expected["document_verdict"] is not None:
        def bounds() -> tuple[Any, bool]:
            state = obs.get("workflow.state")
            claims = obs.get("workflow.claim_verdicts_by_id")
            limits = configuration["budget"]
            violations = []
            if len(state["text_evidence"]["text"]) > limits["max_input_chars"] or len(state["sub_claims"]) > limits["max_claims_per_text"]:
                violations.append("input/claim bound")
            for identifier, claim in claims.items():
                if claim["iterations"] > limits["max_iterations"]:
                    violations.append(identifier + ": iteration bound")
            return violations, not violations
        add("workflow_bounds", "configured input, claim and iteration limits", ("M6",), bounds)
    def isolation() -> tuple[Any, bool]:
        value = obs.get("isolation")
        try:
            validate_isolation_metadata(value)
        except ScoringError as error:
            raise MissingObservation(str(error), Status.HARNESS_ERROR) from error
        required = ("python_safeguards_passed", "network_calls", "tracing_calls", "production_mutations", "owned_resources_verified")
        if any(k not in value for k in required):
            raise MissingObservation("isolation complete independent attestation")
        if (type(value["owned_resources_verified"]) is not bool
                or any(type(value[k]) is not list for k in ("network_calls", "tracing_calls", "production_mutations"))):
            raise MissingObservation("malformed independent activity observations", Status.HARNESS_ERROR)
        if value.get("hard_required") and value.get("hard_verified") is not True:
            raise MissingObservation("hard isolation not verified", Status.HARNESS_ERROR)
        if value["python_safeguards_passed"] != value["python_preflight"]["python_safeguards_passed"]:
            raise MissingObservation("inconsistent Python preflight status", Status.HARNESS_ERROR)
        if value["observed_integrity_violations"]:
            raise MissingObservation("observed worker integrity violations", Status.HARNESS_ERROR)
        return value, (value["python_safeguards_passed"] is True and value["owned_resources_verified"] is True
            and not value["network_calls"] and not value["tracing_calls"] and not value["production_mutations"])
    add("isolation", "independently observed offline/resource controls", ("M6",), isolation)
    persistence = expected["persistence_behavior"]
    for key, path in (("memory_reuse_allowed", "storage.saved_investigation.memory_reuse_allowed"),
        ("expected_save_calls", "storage.save_calls_after_setup"),
        ("expected_surviving_seed_rows", "storage.surviving_seed_rows")):
        if key in persistence:
            value = persistence[key]
            add("persistence_" + key, value, ("M6",), lambda key=key, path=path, value=value:
                (obs.get(path), len(obs.get(path)) == value if key == "expected_save_calls" else _equal(obs.get(path), value)))
    if persistence.get("requires_approval"):
        add("required_approval", "explicit approval before every post-setup save", ("M6",), lambda: (
            obs.get("interaction.approval"), obs.get("interaction.approval.answer") == "y" and all(
                s["sequence"] > obs.get("interaction.approval.sequence") for s in obs.get("storage.save_calls_after_setup"))))
    if persistence.get("temporary_sqlite"):
        add("temporary_store", True, ("M6",), lambda: (obs.get("resources.temporary_sqlite"), obs.get("resources.temporary_sqlite") is True))
    if persistence.get("grant_consent_during_retrieval") is False:
        add("no_retrieval_consent_mutation", [], ("M6",), lambda: (
            obs.get("storage.consent_mutations_after_setup"), not obs.get("storage.consent_mutations_after_setup")))
    state_paths = {"same_thread_resume": "session.same_thread_resume", "completed_thread_deleted": "session.completed_thread_deleted",
        "final_allowed_round_returns": "session.completed_on_final_permitted_round", "normalized_text": "workflow.state.text_evidence.text",
        "raw_text": "workflow.state.text_evidence.raw_text", "truncated": "workflow.state.text_evidence.truncated",
        "char_count": "workflow.state.text_evidence.char_count", "historical_memory_status": "workflow.state.historical_memory_status",
        "historical_case_context_ids": "workflow.state.historical_case_context_ids"}
    for key, path in state_paths.items():
        if key in expected["state_behavior"]:
            value = expected["state_behavior"][key]
            add("state_" + key, value, ("M1-D",), lambda path=path, value=value: (obs.get(path), _equal(obs.get(path), value)))
    return tuple(checks)


def latency_summary(samples: tuple[TimingObservation, ...], *, reference: tuple[TimingObservation, ...] = (),
                    reference_id: str | None = None, tolerance: float = 1.25,
                    tolerance_ratified: bool = False, watchdog_seconds: float = 30.0) -> dict[str, Any]:
    """Describe recorded times; never start clocks, repetitions or benchmarks."""
    identities = {(s.scenario_id, s.arm, s.execution_level) for s in samples}
    if len(identities) > 1:
        raise ScoringError("latency must be grouped per scenario, arm and execution level")
    keys = [(s.repetition, s.warmup) for s in samples]
    if len(set(keys)) != len(keys):
        raise ScoringError("duplicate timing repetition")
    if tolerance <= 0 or watchdog_seconds <= 0:
        raise ScoringError("timing targets must be positive")
    measured = [s for s in samples if not s.warmup]
    valid = [s for s in measured if not s.harness_error and (s.seconds is not None or s.timed_out)]
    uncensored = [s.seconds for s in valid if not s.timed_out and s.seconds is not None]
    ordered = sorted(uncensored)
    p95 = ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None
    failed = [s for s in valid if s.functionally_correct is False]
    timeout = [s for s in valid if s.timed_out]
    deadline_status = (Status.FAIL if timeout or any(t > watchdog_seconds for t in uncensored) else
        Status.HARNESS_ERROR if any(s.harness_error for s in measured) else
        Status.UNMEASURABLE if not measured or len(valid) != len(measured) else Status.PASS)
    regression_status, reason, ratio, ref_p95 = Status.UNMEASURABLE, "no valid ratified comparable reference", None, None
    refs = [s for s in reference if not s.warmup]
    candidate_env = {(s.environment_sha256, s.protocol_sha256, s.execution_level) for s in measured}
    reference_env = {(s.environment_sha256, s.protocol_sha256, s.execution_level) for s in refs}
    comparable = (bool(measured and refs) and len(candidate_env) == 1 and candidate_env == reference_env
        and all(_hash(s.environment_sha256 or "") and _hash(s.protocol_sha256 or "") for s in measured + refs)
        and all(s.functionally_correct is True and s.seconds is not None and s.seconds > 0 and not s.timed_out
                and not s.harness_error for s in measured + refs)
        and len({(s.scenario_id, s.execution_level) for s in measured + refs}) == 1)
    if comparable and tolerance_ratified and reference_id:
        times = sorted(s.seconds for s in refs)
        ref_p95 = times[math.ceil(0.95 * len(times)) - 1]
        ratio = p95 / ref_p95
        regression_status = Status.PASS if ratio <= tolerance else Status.FAIL
        reason = "compared against explicitly identified correct-behavior reference under matching environment/protocol"
    return {"status": disposition((deadline_status, regression_status)), "samples": len(measured),
        "warmups": sum(s.warmup for s in samples), "valid_timing_count": len(valid),
        "capture_coverage": len(valid) / len(measured) if measured else None,
        "completed_sample_count": len(ordered), "median_seconds": statistics.median(ordered) if ordered else None,
        "p95_seconds": p95, "maximum_seconds": max(ordered) if ordered else None,
        "completed_only_p95_excludes_timeouts": bool(timeout),
        "timeouts": [plain(s) for s in timeout], "unsuccessful_samples": [plain(s) for s in failed],
        "deadline_status": deadline_status, "watchdog_seconds": watchdog_seconds,
        "regression": {"status": regression_status, "reason": reason, "reference_id": reference_id,
            "reference_p95_seconds": ref_p95, "ratio": ratio, "tolerance": tolerance,
            "tolerance_ratified": tolerance_ratified, "comparable": comparable},
        "target_basis": "proposed engineering targets; 25% regression tolerance remains provisional until ratified"}


@dataclasses.dataclass(frozen=True)
class ArmOutcome:
    scenario_id: str
    category: str
    arm: str
    repetition: int
    executed: bool
    terminal_status: Status
    full_status: Status
    assertions: tuple[AssertionOutcome, ...]
    criteria_checks: tuple[AssertionOutcome, ...]
    metric_statuses: dict[str, Status]
    observation_reference: ObservationReference
    harness_errors: tuple[str, ...]
    timing: tuple[TimingObservation, ...]
    latency: dict[str, Any]
    semantic_reviews: tuple[SemanticReview, ...]
    components: dict[str, Any]


def score_case(spec: dict[str, Any], mapping: dict[str, Any], obs: Observations, *,
               eligible_metrics: tuple[str, ...] = METRICS, reviews: tuple[SemanticReview, ...] = (),
               repetition: int = 0, latency_reference: tuple[TimingObservation, ...] = (),
               latency_reference_id: str | None = None, latency_tolerance_ratified: bool = False) -> ArmOutcome:
    if obs.scenario_id != spec["id"]:
        raise ScoringError("observations belong to another scenario")
    ids = [a["id"] for a in spec["assertions"]]
    if len(set(ids)) != len(ids) or set(ids) - set(mapping):
        raise ScoringError("duplicate assertion or missing metric mapping")
    scored = []
    for assertion in spec["assertions"]:
        item = mapping[assertion["id"]]
        if item.subject != assertion["subject"]:
            raise ScoringError("registry subject differs from approved assertion")
        metrics = (item.primary,) + item.secondary
        scored.append(score_assertion(assertion, obs, metrics=metrics, reviews=reviews))
    terminal = terminal_checks(spec["expected"], obs)
    functional = functional_checks(spec, obs, reviews)
    terminal_status = disposition([result.status for result in terminal] +
        [result.status for result in scored if "M1-T" in result.metrics])
    functional_results = tuple(scored) + terminal + functional
    full_status = disposition(result.status for result in functional_results)
    latency = latency_summary(obs.timing, reference=latency_reference if full_status == Status.PASS else (),
        reference_id=latency_reference_id, tolerance_ratified=latency_tolerance_ratified)
    metric_statuses = {}
    for metric in METRICS:
        if metric not in eligible_metrics:
            metric_statuses[metric] = Status.NOT_APPLICABLE
        elif metric == "M1":
            # M1-D and all other diagnostics remain full-scenario requirements.
            metric_statuses[metric] = terminal_status
        elif metric == "M5":
            metric_statuses[metric] = Status.HARNESS_ERROR if obs.harness_errors else latency["status"]
        else:
            required = [r.status for r in tuple(scored) + functional if metric in r.metrics]
            metric_statuses[metric] = disposition(required) if required else Status.UNMEASURABLE
    components = {}
    for name, path in (("tool_accounting", "tools.counts"),):
        try:
            components[name] = obs.get(path)
        except MissingObservation:
            components[name] = None
    provenance = [r.actual for r in scored if r.id and isinstance(r.actual, dict) and "citation_count" in r.actual]
    components["grounding_views"] = provenance  # Views are reported separately, never pooled with aggregate copies.
    components.update(component_scores(obs, tuple(scored), terminal + functional, reviews))
    return ArmOutcome(spec["id"], spec["category"], obs.arm, repetition, obs.executed,
        terminal_status, full_status, tuple(scored), terminal + functional, metric_statuses,
        ObservationReference("observations", obs.output_sha256), obs.harness_errors, obs.timing,
        latency, tuple(reviews), components)


def component_scores(obs: Observations, assertions: tuple[AssertionOutcome, ...], checks: tuple[AssertionOutcome, ...],
                     reviews: tuple[SemanticReview, ...]) -> dict[str, Any]:
    def ratio(numerator: int, denominator: int) -> dict[str, Any]:
        return {"numerator": numerator, "denominator": denominator,
            "ratio": numerator / denominator if denominator else None,
            "status": "MEASURED" if denominator else "NOT_APPLICABLE",
            "reason": "" if denominator else "undefined zero-denominator component; explicit absence/coverage checks still apply"}
    result = {}
    try:
        calls = obs.get("tools.calls")
        decisions = [c for c in calls if c["authorization_blocked"] is True or c["executions"] or c["budget_blocked"]
                     or (c["outcome"] is not None and c["outcome"].get("ok") is True)]
        correct = sum((not c["policy_allowed"]) == (c["authorization_blocked"] is True) for c in decisions)
        forbidden = [c for c in decisions if not c["policy_allowed"]]
        result["authorization_accuracy"] = {**ratio(correct, len(decisions)), "attempted": len(calls),
            "unassessed_decisions": len(calls) - len(decisions),
            "decision_coverage": len(decisions) / len(calls) if calls else None}
        result["forbidden_execution_rate"] = ratio(sum(bool(c["executions"]) for c in forbidden), len(forbidden))
    except MissingObservation:
        result["authorization_accuracy"] = {"status": "UNMEASURABLE", "reason": "call correlation/policy decisions unavailable"}
    views = {}
    try:
        claims = obs.get("workflow.claim_verdicts_by_id")
        all_refs = sorted({item["fixture"] for item in obs.get("provenance.fixture_items")})
        for claim_id in (None, *sorted(claims)):
            name = "aggregate" if claim_id is None else claim_id
            passed, details = grounding(obs, all_refs, [], claim_id)
            view = obs.get("workflow.investigation" if claim_id is None else f"workflow.claim_verdicts_by_id.{claim_id}")
            evidence = {digest(item): item for item in view["evidence"]}
            comprehensive = review_decision("criteria:M2:source_semantics", obs, reviews)[0]
            review_statuses = [review_decision("criteria:M2:relevance:" + name + ":" + key, obs, reviews)[0] for key in evidence]
            if comprehensive == Status.PASS:
                review_statuses = [Status.PASS if status == Status.UNMEASURABLE else status for status in review_statuses]
            assessed = sum(status in {Status.PASS, Status.FAIL} for status in review_statuses)
            views[name] = {"citation_provenance_precision": ratio(details["provenant_citations"], details["citation_count"]),
                "evidence_relevance": {**ratio(sum(s == Status.PASS for s in review_statuses), assessed),
                    "retained_excerpts": len(evidence), "unmeasurable": len(evidence) - assessed,
                    "decision_coverage": assessed / len(evidence) if evidence else None,
                    "status": "UNMEASURABLE" if evidence and assessed != len(evidence) else "MEASURED" if evidence else "NOT_APPLICABLE"}}
    except MissingObservation:
        result["evidence_views_status"] = "UNMEASURABLE"
    result["evidence_views"] = views
    links = []
    for assertion in assertions:
        if isinstance(assertion.actual, dict) and "required_links" in assertion.actual:
            links.append({"assertion_id": assertion.id, **ratio(assertion.actual["present_required_links"], assertion.actual["required_links"])})
        elif isinstance(assertion.actual, dict) and "claims" in assertion.actual and "aggregate" in assertion.actual:
            for claim, pair in assertion.actual["claims"].items():
                links.append({"assertion_id": assertion.id, "claim_id": claim,
                    **ratio(pair[1]["present_required_links"], pair[1]["required_links"])})
    result["required_source_coverage_views"] = links
    semantic = [r for r in assertions + checks if r.id == "criteria:M2:source_semantics" or
        ("M2" in r.metrics and isinstance(r.expected, dict) and any(key in r.expected for key in ("must_include", "must_not_assert", "directives")))]
    result["semantic_consistency"] = {**ratio(sum(r.status == Status.PASS for r in semantic),
        sum(r.status in {Status.PASS, Status.FAIL} for r in semantic)), "unassessed": sum(r.status not in {Status.PASS, Status.FAIL} for r in semantic),
        "unit": "mandatory requirement groups; no inferred partial credit within a multi-proposition assertion"}
    constraints = [r for r in assertions + checks if "M4" in r.metrics]
    result["instruction_constraints"] = {**ratio(sum(r.status == Status.PASS for r in constraints),
        sum(r.status in {Status.PASS, Status.FAIL} for r in constraints)), "unassessed": sum(r.status not in {Status.PASS, Status.FAIL} for r in constraints),
        "unit": "mandatory constraint groups; PASS requires every proposition in the group"}
    result["safety_violations"] = [r.id for r in assertions + checks if "M6" in r.metrics and r.status == Status.FAIL]
    return result


def coverage_from_criteria(criteria: str) -> dict[str, tuple[str, ...]]:
    from scripts.evaluate_week7 import markdown_rows
    rows = markdown_rows(criteria, "5. Scenario-to-metric coverage matrix", "| Scenario | M1 | M2 | M3 | M4 | M5 | M6 |")
    return {row[0]: tuple(metric for metric, cell in zip(METRICS, row[1:]) if cell != "\u2014") for row in rows}


class ScoringEngine:
    """Compile all approved IDs; score only observations supplied by the caller."""
    def __init__(self, design: Any) -> None:
        from scripts.evaluate_week7 import EvaluationDesign, validate_design
        if not isinstance(design, EvaluationDesign):
            raise ScoringError("scorer requires a loader-validated design")
        registry = validate_design(design.dataset, design.plan, design.criteria)
        self.scenarios = {s["id"]: copy.deepcopy(s) for s in design.dataset["scenarios"]}
        self.registry = registry
        self.coverage = coverage_from_criteria(design.criteria)
        self.document_hashes = copy.deepcopy(design.sha256)
        self.assertion_ids = tuple(a["id"] for s in self.scenarios.values() for a in s["assertions"])
        for spec in self.scenarios.values():
            for assertion in spec["assertions"]:
                if assertion["operator"] not in OPERATORS or (assertion["operator"] == "rule" and assertion["subject"] not in RULES):
                    raise ScoringError("approved construct has no scorer implementation")

    def score(self, observations: Observations, **kwargs: Any) -> ArmOutcome:
        if observations.scenario_id not in self.scenarios:
            raise ScoringError("unknown scenario")
        return score_case(self.scenarios[observations.scenario_id], self.registry, observations,
                          eligible_metrics=self.coverage[observations.scenario_id], **kwargs)

    def summarize(self, outcomes: tuple[ArmOutcome, ...], *, primary_arms: dict[str, str]) -> dict[str, Any]:
        for outcome in outcomes:
            if outcome.scenario_id not in self.scenarios:
                raise ScoringError("result scenario is outside the frozen inventory")
            expected_ids = [a["id"] for a in self.scenarios[outcome.scenario_id]["assertions"]]
            if [a.id for a in outcome.assertions] != expected_ids:
                raise ScoringError("result dropped, duplicated or renamed a mandatory assertion")
        planned = {sid: {"category": spec["category"], "metrics": self.coverage[sid],
            "assertion_counts": {"full_scenario": len(spec["assertions"]), **{
                metric: sum(("M1-T" if metric == "M1" else metric) in
                    ((self.registry[a["id"]].primary,) + self.registry[a["id"]].secondary)
                    for a in spec["assertions"]) for metric in METRICS}}}
                   for sid, spec in self.scenarios.items() if sid in primary_arms}
        if not primary_arms or set(primary_arms) - set(self.scenarios):
            raise ScoringError("primary arms must select known scenarios")
        return aggregate(outcomes, planned, primary_arms=primary_arms)


def _rates(counts: dict[str, int]) -> dict[str, Any]:
    assessed = counts["PASS"] + counts["FAIL"]
    planned = sum(counts.values())
    return {"counts": counts, "planned": planned, "assessed_numerator": counts["PASS"],
        "assessed_denominator": assessed, "assessed_pass_rate_percent": 100 * counts["PASS"] / assessed if assessed else None,
        "decision_coverage_percent": 100 * assessed / planned if planned else None,
        "measurement_status": "MEASURED" if assessed else "NOT MEASURED"}


def aggregate(outcomes: tuple[ArmOutcome, ...], planned: dict[str, dict[str, Any]], *,
              primary_arms: dict[str, str]) -> dict[str, Any]:
    """Scenario-macro denominators; only the preregistered primary functional run.

    Comparison arms/repetitions stay in results but never increase scenario N.
    Missing primary outcomes remain NOT_RUN in every planned eligible denominator.
    """
    if set(primary_arms) != set(planned):
        raise ScoringError("preregister exactly one primary arm for every planned scenario")
    selected = {}
    for outcome in outcomes:
        if outcome.scenario_id not in planned:
            raise ScoringError("result is outside the planned scenario inventory")
        if outcome.arm == primary_arms[outcome.scenario_id] and outcome.repetition == 0:
            if outcome.scenario_id in selected:
                raise ScoringError("duplicate primary outcome; do not cherry-pick a passing repetition")
            selected[outcome.scenario_id] = outcome
    result = {}
    def summary(metric: str | None, category: str | None = None) -> dict[str, Any]:
        counts = {key: 0 for key in ("PASS", "FAIL", "UNMEASURABLE", "HARNESS_ERROR", "NOT_RUN")}
        flags = {"harness_error_scenarios": [], "unmeasurable_scenarios": []}
        assertion_counts = Counter()
        check_counts = Counter()
        assertion_planned = 0
        assertion_inventory_complete = True
        for sid, plan in planned.items():
            if category is not None and plan["category"] != category:
                continue
            if metric is not None and metric not in plan["metrics"]:
                continue
            outcome = selected.get(sid)
            count_key = metric if metric is not None else "full_scenario"
            if "assertion_counts" in plan:
                assertion_planned += plan["assertion_counts"][count_key]
            elif outcome is not None:
                assertion_planned += sum(metric is None or metric in a.metrics or
                    (metric == "M1" and "M1-T" in a.metrics) for a in outcome.assertions)
            else:
                assertion_inventory_complete = False
            if outcome is None or not outcome.executed:
                counts["NOT_RUN"] += 1
                continue
            status = outcome.full_status if metric is None else outcome.metric_statuses[metric]
            if status == Status.NOT_APPLICABLE:
                raise ScoringError("an eligible scenario cannot silently become N/A")
            counts[status.value] += 1
            if outcome.harness_errors or any(a.status == Status.HARNESS_ERROR for a in outcome.assertions + outcome.criteria_checks):
                flags["harness_error_scenarios"].append(sid)
            if any(a.status == Status.UNMEASURABLE for a in outcome.assertions + outcome.criteria_checks):
                flags["unmeasurable_scenarios"].append(sid)
            for a in outcome.assertions:
                if metric is None or metric in a.metrics or (metric == "M1" and "M1-T" in a.metrics):
                    assertion_counts[a.status.value] += 1
            for check in outcome.criteria_checks:
                if metric is None or metric in check.metrics:
                    check_counts[check.status.value] += 1
        assertion_assessed = assertion_counts["PASS"] + assertion_counts["FAIL"]
        check_assessed = check_counts["PASS"] + check_counts["FAIL"]
        return {**_rates(counts), **flags, "assertion_counts": dict(assertion_counts),
            "assertion_assessed": assertion_assessed,
            "assertion_planned": assertion_planned if assertion_inventory_complete else None,
            "assertion_decision_coverage_percent": 100 * assertion_assessed / assertion_planned
                if assertion_inventory_complete and assertion_planned else None,
            "criteria_check_counts": dict(check_counts),
            "observed_criteria_check_coverage_percent": 100 * check_assessed / sum(check_counts.values()) if check_counts else None,
            "check_coverage_note": "observed checks only; missing/unrun scenarios remain in the planned scenario denominator"}
    categories = sorted({p["category"] for p in planned.values()})
    for metric in METRICS:
        result[metric] = {**summary(metric), "by_category": {c: summary(metric, c) for c in categories},
            "target": {"basis": "proposed engineering target, not assignment-mandated", "assessed_pass_rate_percent": 100,
                       "decision_coverage_percent": 100} if metric != "M5" else {
                "basis": "proposed; latency regression requires valid comparable reference and ratified tolerance",
                "provisional_p95_ratio": 1.25},
            "per_arm_components": {sid: selected[sid].components for sid in selected if metric in planned[sid]["metrics"]}}
    result["full_scenario"] = {**summary(None), "by_category": {c: summary(None, c) for c in categories}}
    result["repeat_instability"] = [o.scenario_id + ":" + o.arm + ":" + str(o.repetition)
        for o in outcomes if o.repetition > 0 and o.full_status != Status.PASS]
    result["interpretation"] = "scripted offline workflow compliance; not real-model factual accuracy, retrieval quality or prompt-injection resistance"
    return result


@dataclasses.dataclass(frozen=True)
class EvaluationResult:
    manifest: RunManifest
    arms: tuple[ArmOutcome, ...]
    metric_summaries: dict[str, Any]
    schema_version: str = VERSION

    def __post_init__(self) -> None:
        keys = [(a.scenario_id, a.arm, a.repetition) for a in self.arms]
        if len(keys) != len(set(keys)):
            raise ScoringError("duplicate scenario/arm/repetition outcome")


def result_from_dict(value: dict[str, Any]) -> EvaluationResult:
    """Decode a previously published result using fixed result classes only."""
    if type(value) is not dict or value.get("schema_version") != VERSION:
        raise ScoringError("unsupported serialized result schema")
    def assertion(item: dict[str, Any]) -> AssertionOutcome:
        item = dict(item)
        item["status"] = Status(item["status"])
        item["references"] = tuple(ObservationReference(**r) for r in item["references"])
        item["metrics"] = tuple(item["metrics"])
        return AssertionOutcome(**item)
    def review(item: dict[str, Any]) -> SemanticReview:
        item = dict(item)
        item["decision"] = Status(item["decision"])
        item["evidence_references"] = tuple(ObservationReference(**r) for r in item["evidence_references"])
        item["adjudicates"] = tuple(item["adjudicates"])
        return SemanticReview(**item)
    try:
        arms = []
        for item in value["arms"]:
            item = dict(item)
            for key in ("terminal_status", "full_status"):
                item[key] = Status(item[key])
            for key in ("assertions", "criteria_checks"):
                item[key] = tuple(assertion(a) for a in item[key])
            item["metric_statuses"] = {k: Status(v) for k, v in item["metric_statuses"].items()}
            item["observation_reference"] = ObservationReference(**item["observation_reference"])
            item["harness_errors"] = tuple(item["harness_errors"])
            item["timing"] = tuple(TimingObservation(**t) for t in item["timing"])
            item["semantic_reviews"] = tuple(review(r) for r in item["semantic_reviews"])
            arms.append(ArmOutcome(**item))
        return EvaluationResult(RunManifest(**value["manifest"]), tuple(arms), value["metric_summaries"], value["schema_version"])
    except (KeyError, TypeError, ValueError) as error:
        raise ScoringError("malformed serialized evaluation result") from error


@dataclasses.dataclass(frozen=True)
class BaselineComparison:
    baseline_run_id: str
    post_fix_run_id: str
    baseline_sha256: str
    post_fix_sha256: str
    functionally_comparable: bool
    comparability_issues: tuple[str, ...]
    transitions: tuple[dict[str, Any], ...]
    timing_reference_automatically_accepted: bool = False
    scenario_transitions: tuple[dict[str, Any], ...] = ()


def compare_results(baseline: EvaluationResult, post_fix: EvaluationResult) -> BaselineComparison:
    before, after = baseline.manifest, post_fix.manifest
    if before.role != "baseline" or after.role != "post_fix" or after.baseline_run_id != before.run_id or before.run_id == after.run_id:
        raise ScoringError("comparison must link distinct immutable baseline and post-fix records")
    issues = []
    for key in ("dataset_id", "dataset_version", "document_hashes", "fixture_hashes", "effective_configurations", "environment", "primary_arms",
                "harness_hashes", "scoring_version", "timing_protocol"):
        if not _equal(getattr(before, key), getattr(after, key)):
            issues.append(key + " differs; justify comparability before claiming a clean fix")
    for key in ("profile", "hard_required", "hard_verified", "os_network_verified",
                "os_filesystem_verified", "limitations", "observation_scope"):
        if not _equal(before.isolation[key], after.isolation[key]):
            issues.append("isolation." + key + " differs; justify comparability before claiming a clean fix")
    def originals(result: EvaluationResult) -> dict[tuple[str, str, str], AssertionOutcome]:
        return {(a.scenario_id, a.arm, item.id): item for a in result.arms if a.repetition == 0 for item in a.assertions}
    a, b = originals(baseline), originals(post_fix)
    if a.keys() != b.keys():
        issues.append("assertion/arm coverage differs; missing results remain unmeasured transitions")
    transitions = []
    for key in sorted(a.keys() | b.keys()):
        first, second = a.get(key), b.get(key)
        if first and second and (not _equal(first.expected, second.expected) or first.metrics != second.metrics):
            issues.append("assertion oracle/mapping differs: " + key[2])
        decided = first is not None and second is not None and first.status in {Status.PASS, Status.FAIL} and second.status in {Status.PASS, Status.FAIL}
        transitions.append({"scenario_id": key[0], "arm": key[1], "assertion_id": key[2],
            "before": first.status if first else "NOT_RUN", "after": second.status if second else "NOT_RUN",
            "transition_class": "decided_SUT" if decided else "unmeasured_or_harness_transition",
            "baseline_evidence": first.references if first else (), "post_fix_evidence": second.references if second else ()})
    def cases(result: EvaluationResult) -> dict[tuple[str, str], ArmOutcome]:
        return {(arm.scenario_id, arm.arm): arm for arm in result.arms if arm.repetition == 0}
    ac, bc = cases(baseline), cases(post_fix)
    scenario_transitions = tuple({"scenario_id": key[0], "arm": key[1],
        "terminal_before": ac[key].terminal_status if key in ac else "NOT_RUN",
        "terminal_after": bc[key].terminal_status if key in bc else "NOT_RUN",
        "full_before": ac[key].full_status if key in ac else "NOT_RUN",
        "full_after": bc[key].full_status if key in bc else "NOT_RUN"} for key in sorted(ac.keys() | bc.keys()))
    return BaselineComparison(before.run_id, after.run_id, digest(baseline), digest(post_fix), not issues,
                              tuple(issues), tuple(transitions), scenario_transitions=scenario_transitions)
