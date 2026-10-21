"""Evaluation supervisor and disposable-worker protocol. Imports are inert.

Only the explicit evaluate_week7.py run command starts approved scenarios.
Python guards provide controlled offline observation, not an OS security sandbox.
Workers never receive a result-directory path. Only the supervisor publishes.
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import faulthandler
import hashlib
import json
import math
import os
import platform
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PREFIX = "W7_WORKER "
MAX_LINE = 8 * 1024 * 1024
SETUP_STACK_DUMP_SECONDS = 20


class RunnerError(ValueError):
    """Invalid plan, protocol or publication; never a claim verdict."""


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def sha(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def _identifier(value: str) -> str:
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,100}", value):
        raise RunnerError("identifiers must contain only ASCII letters, digits, underscores or hyphens")
    return value


def application_identity(repository: Path) -> dict[str, str]:
    paths = sorted((repository / "src").rglob("*.py")) + [repository / "prompts/prompts.yml"]
    result = {}
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(repository.resolve()):
            raise RunnerError("application artifact escapes repository")
        result[path.relative_to(repository).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    if not result:
        raise RunnerError("no application artifacts")
    return result


def git_identity(repository: Path) -> dict[str, Any]:
    # Disable optional index writes and configured fsmonitor subprocesses.
    base = ["git", "--no-optional-locks", "-c", "safe.directory=" + repository.resolve().as_posix(),
            "-c", "core.fsmonitor=false", "-C", str(repository)]
    def read(*args: str) -> str:
        return subprocess.run([*base, *args], check=True, capture_output=True, text=True, timeout=10).stdout.strip()
    return {"git_commit": read("rev-parse", "HEAD"), "branch": read("branch", "--show-current"),
            "working_tree": {"porcelain_v1": read("status", "--porcelain=v1", "--untracked-files=all")}}


def environment_identity() -> dict[str, Any]:
    from importlib.metadata import distributions
    return {"python": sys.version, "executable": str(Path(sys.executable).resolve()),
            "platform": platform.platform(), "machine": platform.machine(), "processors": os.cpu_count(),
            "dependencies": sorted((d.metadata.get("Name", ""), d.version) for d in distributions())}


def plan_jobs(design: Any, selected: list[str] | None) -> list[dict[str, Any]]:
    inventory = {s["id"]: s for s in design.dataset["scenarios"]}
    ids = list(inventory) if selected is None else selected
    if not ids or len(ids) != len(set(ids)) or set(ids) - set(inventory):
        raise RunnerError("scenario selection must be unique, nonempty and in the approved inventory")
    jobs = []
    for sid in ids:
        spec = inventory[sid]
        comparisons = [a for a in spec["assertions"] if a["subject"] in {"normalization_equivalence", "history_isolation"}]
        if len(comparisons) > 1:
            raise RunnerError("ambiguous comparison arm")
        if comparisons:
            rule = comparisons[0]
            baseline = rule["expected"].get("baseline_scenario_ref", sid)
            if baseline not in inventory:
                raise RunnerError("comparison scenario is unresolved")
            jobs.append({"scenario_id": baseline, "owner": sid, "arm": "comparison", "primary": False,
                         "history_disabled": rule["subject"] == "history_isolation"})
        jobs.append({"scenario_id": sid, "owner": sid, "arm": "primary", "primary": True, "history_disabled": False})
    return jobs


def dispatch_kind(spec: dict[str, Any]) -> str:
    cfg = spec["configuration"]
    if spec["execution_level"] not in {"G", "D", "B"}:
        raise RunnerError("unsupported execution level")
    return ("specialized" if spec["execution_level"] != "G" or cfg["historical_memory_enabled"]
            or cfg.get("search_adapter") or cfg["store"] != "none"
            or spec["scripted_responses"]["interaction"].get("answers") else "workflow")


def _driver(design: Any, spec: dict[str, Any], job: dict[str, Any], context: Any) -> Any:
    from scripts import evaluate_week7 as loader
    if dispatch_kind(spec) == "specialized":
        return loader.prepare_specialized(design, spec["id"], job["arm"],
            history_disabled_comparison=job["history_disabled"], execution_context=context)
    return loader.prepare_workflow(design, spec["id"], job["arm"], execution_context=context)


def _synthetic_driver(job: dict[str, Any], context: Any) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """Private test fixture transport, deliberately unavailable from the run CLI.

    UNIT-* data cannot name an approved scenario, select Python code or import a
    provider. The same real driver, ports and policy gates are exercised.
    """
    from scripts import week7_runtime as runtime, week7_workflow as workflow, week7_specialized as specialized
    from scripts.evaluate_week7 import ASSERTION_COUNTS
    if not job["scenario_id"].startswith("UNIT-") or job["scenario_id"] in ASSERTION_COUNTS:
        raise RunnerError("synthetic transport requires unrelated UNIT-* identifiers")
    data = job["synthetic"]
    spec, fixtures = data["spec"], data["fixtures"]
    observations = runtime.ObservationLedger(job["scenario_id"], job["arm"])
    scripts = spec["scripted_responses"]
    providers = runtime.ProviderScripts(scripts["providers"], fixtures, observations)
    bundle = runtime.RuntimeBundle(job["scenario_id"], job["arm"], observations, runtime.ScriptedModel(scripts, observations),
        runtime.ControlledCorpus(providers), runtime.ControlledWeb(providers), runtime.ControlledRawSearch(providers),
        runtime.ControlledCritic(providers), runtime.RuntimeResources(observations, save_fault=data.get("save_fault")))
    cfg = spec["configuration"]
    config = workflow.WorkflowConfig(cfg["mode"], cfg["budget"], cfg["store"] in {
        "fresh_temporary_sqlite", "fresh_temporary_sqlite_with_failing_save_wrapper"}, cfg["approval_enabled"],
                                     cfg["historical_memory_enabled"] and not job["history_disabled"], cfg["allowed_tools"])
    if job.get("setup_only") is True:
        try:
            return workflow.WorkflowDriver(bundle, config, execution_context=context), spec, fixtures
        except BaseException:
            bundle.resources.close()
            raise
    options = specialized.SpecializedOptions(path={"G": "graph", "D": "adapter", "B": "api"}[spec["execution_level"]],
        request=spec["input"] if spec["execution_level"] == "B" else None,
        answers=tuple(scripts["interaction"].get("answers", [])), **data.get("options", {}))
    return specialized._create(bundle, config, options, execution_context=context), spec, fixtures


def _setup_only(job: dict[str, Any]) -> bool:
    """Setup-only transport is private, synthetic and cannot select approved IDs."""
    selected = job.get("setup_only", False)
    if type(selected) is not bool:
        raise RunnerError("setup_only must be an explicit boolean")
    if selected:
        sid = job.get("scenario_id")
        spec = job.get("synthetic", {}).get("spec", {})
        if (not isinstance(sid, str) or not sid.startswith("UNIT-") or spec.get("id") != sid
                or spec.get("execution_level") != "G" or spec.get("configuration", {}).get("historical_memory_enabled") is not False):
            raise RunnerError("setup-only diagnostics require an unrelated UNIT-* graph fixture without history")
    return selected


def diagnose_setup(repository: Path, policy: Any, synthetic: dict[str, Any]) -> dict[str, Any]:
    """Construct/dispose one synthetic graph under fresh guards. Never publish/invoke.

    Not exposed by the evaluation CLI or selectable by approved dataset content.
    The supervisor's existing 30-second setup watchdog remains unchanged.
    """
    from scripts import week7_isolation as isolation
    data = copy.deepcopy(synthetic)
    sid = data.get("spec", {}).get("id")
    job = {"scenario_id": sid, "owner": sid, "arm": "primary", "primary": True,
           "history_disabled": False, "synthetic": data, "setup_only": True,
           "application_hashes": application_identity(repository)}
    _setup_only(job)
    context = isolation.prepare_worker_context(repository, policy, run_id="UNIT-SETUP-DIAGNOSTIC",
        worker_id="worker-" + uuid.uuid4().hex, request_sha256=sha(job))
    return supervise(repository, job, context)


def invoke_driver(driver: Any, spec: dict[str, Any]) -> Any:
    from scripts.evaluate_week7 import construct_input
    if spec["execution_level"] == "B":
        return driver.execute()
    value = spec["input"]
    text = construct_input(value["construction"]) if "construction" in value else value["claim"]
    if text != value["claim"]:
        raise RunnerError("input construction differs from approved literal")
    if hasattr(driver, "execute"):
        return driver.execute(text)
    return driver.invoke(text)


def worker_main(repository: Path, run_id: str, worker_id: str) -> int:
    """Private pipe entry point. Bootstrap precedes every application import."""
    from scripts import week7_isolation as isolation
    request = json.loads(sys.stdin.read(MAX_LINE))
    job, wire = request["job"], request["context"]
    lock, sequence = threading.RLock(), 0
    def emit(kind: str, payload: Any) -> None:
        nonlocal sequence
        with lock:
            sequence += 1
            raw = (PREFIX + canonical({"run_id": run_id, "worker_id": worker_id,
                "sequence": sequence, "kind": kind, "payload": payload}) + "\n").encode()
            while raw:
                raw = raw[os.write(1, raw):]
    integrity = isolation.IntegrityLedger(lambda event: emit("integrity", event))
    worker, driver = None, None
    errors, application_exception = [], None
    observation, start, end = None, None, None
    stack_dump_armed, setup_only = False, False
    try:
        setup_only = _setup_only(job)
        # Stdlib thread writes stacks only to the existing supervisor stderr pipe.
        # No files, child process, live service, locals or watchdog extension.
        faulthandler.dump_traceback_later(SETUP_STACK_DUMP_SECONDS, repeat=False, file=sys.stderr, exit=False)
        stack_dump_armed = True
        worker = isolation.bootstrap(repository, integrity, execution_context=wire, run_id=run_id, worker_id=worker_id)
        report = json.loads(worker.execution_context.report_json)
        if report["worker_binding"].get("request_sha256") != sha(job):
            raise isolation.PolicyError("worker request does not match fresh preflight binding")
        for relative, expected in job["application_hashes"].items():
            path = repository / relative
            if (not (relative.startswith("src/") and relative.endswith(".py") or relative == "prompts/prompts.yml")
                    or not path.resolve().is_relative_to(repository) or hashlib.sha256(path.read_bytes()).hexdigest() != expected):
                raise isolation.PolicyError("application artifact mismatch")
        emit("bootstrapped", {"policy": worker.policy_metadata(), "temporary_root": str(worker.root),
                              "guarded": True, "setup_stack_dump_seconds": SETUP_STACK_DUMP_SECONDS})
        from scripts import week7_runtime as runtime, week7_scoring as scoring
        with runtime.observation_sink(lambda event: emit("observation", event)):
            if "synthetic" in job:
                driver, spec, fixtures = _synthetic_driver(job, worker.execution_context)
            else:
                from scripts.evaluate_week7 import load_design
                design = load_design()
                if design.sha256 != job["document_hashes"]:
                    raise isolation.PolicyError("evaluation document identity mismatch")
                spec = next(s for s in design.dataset["scenarios"] if s["id"] == job["scenario_id"])
                fixtures = design.dataset["fixtures"]
                driver = _driver(design, spec, job, worker.execution_context)
            faulthandler.cancel_dump_traceback_later()
            stack_dump_armed = False
            if setup_only:
                driver.require_integrity()
                if any(e["event"] in {"model_call", "provider_execution", "node_start", "workflow_invoke"}
                       for e in driver.observations.events()):
                    raise RunnerError("setup-only diagnostic unexpectedly executed workflow activity")
                emit("setup_complete", {"completed_ns": time.perf_counter_ns(), "invoked": False})
            else:
                start = time.perf_counter_ns()
                emit("invocation_start", {"start_ns": start, "execution_level": spec["execution_level"]})
                try:
                    invoke_driver(driver, spec)
                except (runtime.ScriptError, isolation.PolicyError, isolation.IsolationViolation, RunnerError) as error:
                    errors.append(type(error).__name__ + ": " + str(error))
                except Exception as error:
                    application_exception = {"error_type": type(error).__name__, "message": str(error)}
                finally:
                    end = time.perf_counter_ns()
                    emit("invocation_end", {"end_ns": end, "application_exception": application_exception})
                driver.require_integrity()
                # Independent supervisor supplies the global attestation.
                observation = scoring.plain(driver.capture_for_scoring(fixtures))
    except BaseException as error:
        errors.append(type(error).__name__ + ": " + str(error))
    finally:
        if stack_dump_armed:
            faulthandler.cancel_dump_traceback_later()
        if driver is not None:
            try:
                driver.close()
            except BaseException as error:
                errors.append("driver teardown: " + type(error).__name__)
        metadata = worker.policy_metadata() if worker is not None else None
        owned = (worker is not None and worker.root is not None and
                 not worker._databases and worker.root.is_relative_to(Path(os.environ["TEMP"]).parent))
        if worker is not None:
            try:
                root = worker.root
                worker.close()
                owned = owned and not root.exists()
            except BaseException as error:
                errors.append("worker teardown: " + type(error).__name__)
        emit("final", {"observations": observation, "harness_errors": errors,
            "application_exception": application_exception, "policy": metadata,
            "integrity_count": len(integrity.snapshot()), "owned_resources_verified": owned,
            "start_ns": start, "end_ns": end, "setup_only": setup_only})
    return 3 if errors or integrity.snapshot() else 0


def _frame(line: str, run_id: str, worker_id: str, sequence: int) -> dict[str, Any]:
    if len(line) > MAX_LINE or not line.startswith(PREFIX):
        raise RunnerError("unexpected or oversized worker stdout")
    def invalid_constant(value: str) -> None:
        raise RunnerError("non-finite worker protocol number")
    value = json.loads(line[len(PREFIX):], parse_constant=invalid_constant)
    if (type(value) is not dict or set(value) != {"run_id", "worker_id", "sequence", "kind", "payload"}
            or value["run_id"] != run_id or value["worker_id"] != worker_id
            or type(value["sequence"]) is not int or value["sequence"] != sequence
            or value["kind"] not in {"bootstrapped", "observation", "integrity", "invocation_start", "invocation_end", "setup_complete", "final"}
            or type(value["payload"]) is not dict):
        raise RunnerError("malformed or mismatched worker protocol")
    return value


def supervise(repository: Path, job: dict[str, Any], context: Any, *, timeout: float = 30,
              setup_timeout: float = 30) -> dict[str, Any]:
    """Fresh process per arm; kill on first integrity event or bounded timeout.

    The parent owns the entire temp envelope and removes it even after a kill.
    stdout observations are retained independently of worker completion.
    """
    from scripts import week7_isolation as isolation
    setup_only = _setup_only(job)
    messages, diagnostics, errors = [], [], []
    receipts = []
    timed_out, phase = False, "setup"
    command = [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()), "--worker",
               str(repository), context.run_id, context.worker_id]
    if setup_only:
        # Built-in import timings go to the existing stderr pipe. Enable only
        # for synthetic setup diagnostics; evaluation invocations are unchanged.
        command[4:4] = ["-X", "importtime"]
    with tempfile.TemporaryDirectory(prefix="truthlens-week7-run-worker-") as owned:
        spawn_started_ns = time.monotonic_ns()
        process = subprocess.Popen(command, cwd=owned, env=isolation.clean_environment(Path(owned)),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        spawn_completed_ns = time.monotonic_ns()
        inbox: queue.Queue[Any] = queue.Queue()
        def reader(stream: Any, name: str) -> None:
            try:
                while True:
                    line = stream.readline(MAX_LINE + 1)
                    if not line:
                        break
                    inbox.put((name, line))
            finally:
                stream.close()
                inbox.put((name, None))
        readers = [threading.Thread(target=reader, args=(stream, name), daemon=True)
                   for stream, name in ((process.stdout, "stdout"), (process.stderr, "stderr"))]
        for thread in readers:
            thread.start()
        setup_started_ns = time.monotonic_ns()
        setup_deadline_ns = setup_started_ns + int(setup_timeout * 1e9)
        deadline, closed, terminated = setup_deadline_ns / 1e9, set(), False
        request_sent_ns, terminated_ns, setup_completed_ns = None, None, None
        try:
            process.stdin.write(canonical({"context": context.to_wire(), "job": job}))
            process.stdin.close()
            request_sent_ns = time.monotonic_ns()
            while len(closed) < 2:
                if not terminated and time.monotonic() >= deadline:
                    timed_out = True
                    if phase != "invocation":
                        errors.append(phase + " watchdog expired")
                    process.kill()
                    terminated_ns = time.monotonic_ns()
                    terminated = True
                try:
                    channel, line = inbox.get(timeout=0.03)
                except queue.Empty:
                    continue
                if line is None:
                    closed.add(channel)
                    continue
                if channel == "stderr":
                    diagnostics.append(line)
                    continue
                try:
                    frame = _frame(line, context.run_id, context.worker_id, len(messages) + 1)
                    messages.append(frame)
                    kind, payload = frame["kind"], frame["payload"]
                    received_ns = time.monotonic_ns()
                    receipts.append({"sequence": frame["sequence"], "kind": kind, "received_ns": received_ns})
                    if kind == "setup_complete":
                        if not setup_only or phase != "setup" or payload.get("invoked") is not False:
                            raise RunnerError("unexpected or malformed setup-only completion")
                        setup_completed_ns = received_ns
                        phase, deadline = "finalization", time.monotonic() + setup_timeout
                    if kind == "invocation_start":
                        if phase != "setup" or setup_only:
                            raise RunnerError("duplicate or unordered invocation start")
                        setup_completed_ns = received_ns
                        phase, deadline = "invocation", time.monotonic() + timeout
                    if kind == "invocation_end":
                        if phase != "invocation":
                            raise RunnerError("invocation end without start")
                        phase, deadline = "finalization", time.monotonic() + setup_timeout
                    if kind == "integrity" or kind == "observation" and payload.get("event") == "harness_error":
                        raise RunnerError("independent worker integrity violation")
                except (RunnerError, ValueError, TypeError) as error:
                    errors.append(str(error))
                    if not terminated:
                        process.kill()
                        terminated = True
            process.wait(timeout=5)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            for thread in readers:
                thread.join(timeout=5)
        final = [m["payload"] for m in messages if m["kind"] == "final"]
        if len(final) != 1 and not timed_out:
            errors.append("missing/duplicate final worker result")
        result = final[0] if len(final) == 1 else {}
        events = [m["payload"] for m in messages if m["kind"] == "observation"]
        integrity = [m["payload"] for m in messages if m["kind"] == "integrity"]
        if result:
            if type(result.get("harness_errors")) is not list or not all(type(x) is str for x in result["harness_errors"]):
                errors.append("malformed final harness errors")
            else:
                errors.extend(result["harness_errors"])
            if result.get("integrity_count") != len(integrity):
                errors.append("independent integrity ledger count mismatch")
            snapshot = result.get("observations")
            if snapshot is not None:
                if (type(snapshot) is not dict or type(snapshot.get("events")) is not list
                        or snapshot["events"] != events[:len(snapshot["events"])]):
                    errors.append("final observation snapshot differs from independent stream")
            if type(result.get("policy")) is not dict:
                errors.append("missing final worker policy attestation")
        if process.returncode != 0 and not timed_out:
            errors.append("worker exited abnormally: " + str(process.returncode))
        if not result.get("owned_resources_verified") and result:
            errors.append("worker resource ownership/cleanup unverified")
        boot = [m["payload"] for m in messages if m["kind"] == "bootstrapped"]
        if not timed_out and (len(boot) != 1 or not messages or messages[0]["kind"] != "bootstrapped"
                             or messages[-1]["kind"] != "final"):
            errors.append("incomplete or unordered worker bootstrap/finalization")
        if result and not result.get("harness_errors"):
            if setup_only:
                if (result.get("setup_only") is not True or sum(m["kind"] == "setup_complete" for m in messages) != 1
                        or any(m["kind"] in {"invocation_start", "invocation_end"} for m in messages)):
                    errors.append("setup-only diagnostic missing completion or unexpectedly invoked")
            elif (sum(m["kind"] == "invocation_start" for m in messages) != 1
                    or sum(m["kind"] == "invocation_end" for m in messages) != 1):
                errors.append("completed worker missing invocation timing boundaries")
        for index, event in enumerate(events, 1):
            if (event.get("scenario") != job["scenario_id"] or event.get("arm") != job["arm"]
                    or type(event.get("sequence")) is not int or event["sequence"] != index):
                errors.append("independent observation identity/sequence mismatch")
        if [event.get("sequence") for event in integrity] != list(range(1, len(integrity) + 1)):
            errors.append("independent integrity sequence mismatch")
        if boot and not Path(boot[0]["temporary_root"]).resolve().is_relative_to(Path(owned).resolve()):
            errors.append("worker resource root outside supervisor envelope")
        record = {"job": job, "worker_id": context.worker_id, "preflight": json.loads(context.report_json),
            "messages": messages, "stderr": diagnostics, "errors": list(dict.fromkeys(errors)),
            "timed_out": timed_out, "phase": phase, "watchdog_seconds": timeout,
            "worker_exit_code": process.returncode, "final": result,
            "setup_timing": {"spawn_started_ns": spawn_started_ns, "spawn_completed_ns": spawn_completed_ns,
                "setup_started_ns": setup_started_ns, "setup_deadline_ns": setup_deadline_ns,
                "setup_timeout_seconds": setup_timeout, "request_sent_ns": request_sent_ns,
                "setup_completed_ns": setup_completed_ns, "terminated_ns": terminated_ns,
                "finished_ns": time.monotonic_ns(), "frame_receipts": receipts},
            "import_profile": [{"self_us": int(match[1]), "cumulative_us": int(match[2]), "module": match[3].strip()}
                for line in diagnostics
                if (match := re.match(r"^import time:\s+(\d+)\s+\|\s+(\d+)\s+\|\s+(.+?)\s*$", line))],
            "envelope": owned}
    record["envelope_cleanup_complete"] = not Path(owned).exists()
    return record


def observations_from_worker(record: dict[str, Any], fixtures: dict[str, Any], environment_hash: str,
                             protocol_hash: str) -> Any:
    from scripts import week7_scoring as s
    job, final = record["job"], record["final"]
    messages = record["messages"]
    events = tuple(m["payload"] for m in messages if m["kind"] == "observation")
    integrity = [m["payload"] for m in messages if m["kind"] == "integrity"]
    errors = list(record["errors"])
    starts = [m["payload"] for m in messages if m["kind"] == "invocation_start"]
    ends = [m["payload"] for m in messages if m["kind"] == "invocation_end"]
    if final.get("observations") is not None:
        obs = s.observations_from_dict(final["observations"])
        if (obs.scenario_id, obs.arm) != (job["scenario_id"], job["arm"]):
            raise RunnerError("final observation identity differs from requested arm")
    else:
        obs = s.normalize({"scenario_id": job["scenario_id"], "arm": job["arm"], "events": events,
            "integrity_events": integrity, "executed": bool(starts),
            "execution": {"completion": "timeout" if record["timed_out"] and starts else "failed"}}, fixtures)
    values = copy.deepcopy(obs.values)
    if (not errors and final.get("policy") is not None and final.get("owned_resources_verified") is True
            and not record["timed_out"]):
        policy = copy.deepcopy(final["policy"])
        if policy["python_preflight"] != record["preflight"] or policy["observed_integrity_violations"] != integrity:
            errors.append("worker policy attestation differs from independent supervisor record")
        else:
            policy.update(python_safeguards_passed=True, owned_resources_verified=True,
                network_calls=[e for e in integrity if e["category"] == "network"],
                tracing_calls=[e for e in integrity if e["category"] == "initialization" and "trac" in e["target"]],
                production_mutations=[e for e in integrity if e["category"] in {"filesystem", "database"}])
            s.validate_isolation_metadata(policy)
            values["isolation"] = policy
            values.setdefault("providers", {})["network_calls"] = policy["network_calls"]
    if final.get("application_exception"):
        values.setdefault("execution", {})["exception"] = final["application_exception"]
        values["execution"]["completion"] = "failed"
    timings = ()
    if starts:
        timings = (s.TimingObservation(job["scenario_id"], job["arm"], 0, starts[0]["execution_level"],
            starts[0]["start_ns"], ends[0]["end_ns"] if ends else None,
            timed_out=record["timed_out"] and record["phase"] == "invocation",
            lower_bound_seconds=record["watchdog_seconds"] if record["timed_out"] else None,
            environment_sha256=environment_hash, protocol_sha256=protocol_hash,
            harness_error="; ".join(errors) if errors else None),)
    return dataclasses.replace(obs, values=values, events=events, timing=timings,
        harness_errors=tuple(dict.fromkeys([*obs.harness_errors, *errors])), executed=bool(starts))


def score_observations(engine: Any, observation: Any, watchdog_seconds: float = 30) -> Any:
    """A scorer bug remains a harness error with every original assertion ID."""
    from scripts import week7_scoring as s
    try:
        outcome = engine.score(observation)
        correct = True if outcome.full_status == s.Status.PASS else False if outcome.full_status == s.Status.FAIL else None
        samples = tuple(dataclasses.replace(sample, functionally_correct=correct) for sample in observation.timing)
        latency = s.latency_summary(samples, watchdog_seconds=watchdog_seconds)
        metrics = {**outcome.metric_statuses}
        if metrics.get("M5") != s.Status.NOT_APPLICABLE:
            metrics["M5"] = s.Status.HARNESS_ERROR if outcome.harness_errors else latency["status"]
        return dataclasses.replace(outcome, timing=samples, latency=latency, metric_statuses=metrics)
    except Exception as error:
        reason = "scoring failed: " + type(error).__name__ + ": " + str(error)
        spec = engine.scenarios[observation.scenario_id]
        assertions = tuple(s.AssertionOutcome(a["id"], copy.deepcopy(a["expected"]), None,
            s.Status.HARNESS_ERROR, reason, metrics=(engine.registry[a["id"]].primary,) + engine.registry[a["id"]].secondary)
            for a in spec["assertions"])
        latency = s.latency_summary(observation.timing)
        return s.ArmOutcome(observation.scenario_id, spec["category"], observation.arm, 0, observation.executed,
            s.Status.HARNESS_ERROR, s.Status.HARNESS_ERROR, assertions, (),
            {metric: s.Status.HARNESS_ERROR if metric in engine.coverage[observation.scenario_id]
                else s.Status.NOT_APPLICABLE for metric in s.METRICS},
            s.ObservationReference("observations", observation.output_sha256),
            (*observation.harness_errors, reason), observation.timing, latency, (), {})


class Publisher:
    """Exclusive new directory, exclusive atomic files, completion marker last.

    No existing path is adopted, overwritten or recursively removed. The marker
    is a publication boundary, not a claim that application assertions passed.
    """
    def __init__(self, destination: Path, repository: Path, run_id: str):
        _identifier(run_id)
        path = destination.absolute()
        if path.resolve().is_relative_to(repository.resolve()):
            raise RunnerError("results must be outside the application repository")
        if not path.parent.is_dir() or path.name in {"", ".", ".."} or any(c in path.name for c in ':<>"|?*'):
            raise RunnerError("results require a new named directory under an existing parent")
        for part in (path, *path.parents):
            if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
                raise RunnerError("result paths cannot use symlinks or junctions")
        path.mkdir()  # exist_ok=False; races fail closed.
        self.root, self.hashes = path, {}
        self.write("owner.json", {"run_id": _identifier(run_id)})

    def write(self, name: str, value: Any) -> None:
        from scripts.week7_scoring import dumps
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.json", name):
            raise RunnerError("publication requires a fixed JSON basename")
        destination = self.root / name
        temporary = self.root / (".pending-" + uuid.uuid4().hex)
        raw = dumps(value).encode("utf-8")
        try:
            with temporary.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # A hard-link commit is atomic and fails if destination exists.
            # Unlike replace(), it cannot overwrite an earlier artifact.
            os.link(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        self.hashes[name] = hashlib.sha256(raw).hexdigest()

    def finish(self, status: str) -> None:
        self.write("COMPLETE.json", {"publication_status": status, "artifacts": dict(self.hashes)})


def load_baseline(path: Path) -> tuple[Any, str]:
    from scripts import week7_scoring as s
    if path.name != "result.json" or path.is_symlink() or not path.is_file():
        raise RunnerError("baseline must be a published result.json")
    index = json.loads((path.parent / "COMPLETE.json").read_text(encoding="utf-8"))
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if index["artifacts"].get("result.json") != digest:
        raise RunnerError("baseline result hash does not match publication index")
    result = s.result_from_dict(json.loads(raw))
    if result.manifest.role != "baseline":
        raise RunnerError("post-fix comparison requires an immutable baseline")
    return result, digest


def run_design(design: Any, *, repository: Path, policy: Any, results_dir: Path, run_id: str,
               selected: list[str] | None = None, role: str = "baseline", baseline_path: Path | None = None,
               timeout: float = 30, engine: Any = None, synthetic: dict[str, Any] | None = None) -> tuple[int, Path]:
    """Supervisor only. CLI supplies validated approved documents; tests inject UNIT data."""
    from scripts import week7_isolation as isolation, week7_scoring as s
    _identifier(run_id)
    if not isinstance(policy, isolation.IsolationPolicy):
        raise isolation.PolicyError("run requires an explicit valid isolation policy")
    if role not in {"baseline", "post_fix"} or (role == "post_fix") != (baseline_path is not None):
        raise RunnerError("post_fix requires --baseline-result; baseline forbids it")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 300:
        raise RunnerError("watchdog seconds must be positive and <= 300")
    if policy.profile == "hard":
        isolation.require_hard_isolation()
    jobs = plan_jobs(design, selected)
    specs = {spec["id"]: spec for spec in design.dataset["scenarios"]}
    if synthetic is not None and (set(synthetic) != set(specs) or any(not sid.startswith("UNIT-") for sid in specs)):
        raise RunnerError("synthetic runs must use an entirely separate UNIT-* inventory")
    code, preflight = isolation.preflight(repository, policy=policy)
    if code != 0:
        raise isolation.PolicyError("run preflight failed; no evaluation worker launched")
    baseline, baseline_hash = load_baseline(baseline_path) if baseline_path is not None else (None, None)
    if baseline is not None and baseline.manifest.run_id == run_id:
        raise RunnerError("post-fix run must have a new identity")
    identity = git_identity(repository)
    application = application_identity(repository)
    environment = environment_identity()
    protocol = {"scope": "one preregistered functional invocation per arm; no latency benchmark",
        "watchdog_seconds": timeout, "setup_watchdog_seconds": 30, "repetitions": 1, "warmups": 0,
        "p95_comparison": "unmeasurable: no ratified reference"}
    engine = s.ScoringEngine(design) if engine is None else engine
    primary = {job["scenario_id"]: "primary" for job in jobs if job["primary"]}
    metadata = {"profile": preflight["profile"], "acknowledgment": preflight["acknowledgment"],
        "python_preflight": preflight, "hard_required": False, "hard_verified": False,
        "os_network_verified": False, "os_filesystem_verified": False, "limitations": list(isolation.LIMITATIONS),
        "observation_scope": "supervisor-captured guarded Python operations; no OS sandbox",
        "observed_integrity_violations": []}
    manifest = s.RunManifest(run_id=run_id, role=role, actual_started_at_utc=datetime.now(timezone.utc).isoformat(),
        **identity, dataset_id=design.dataset["dataset_id"], dataset_version=design.dataset["version"],
        document_hashes=design.sha256, harness_hashes=isolation.harness_identity(repository),
        fixture_hashes={key: s.digest(value) for key, value in design.dataset["fixtures"].items()},
        environment=environment, timing_protocol=protocol, effective_configurations={sid: specs[sid]["configuration"] for sid in primary},
        primary_arms=primary, isolation=metadata, baseline_run_id=baseline.manifest.run_id if baseline else None,
        application_hashes=application)
    publisher = Publisher(results_dir, repository, run_id)
    publisher.write("run.json", {"manifest": manifest, "jobs": jobs, "baseline_sha256": baseline_hash})
    outcomes, observed, comparisons, failures, all_integrity = [], {}, {}, [], []
    for planned in jobs:
        worker_id = "worker-" + uuid.uuid4().hex
        job = {**planned, "document_hashes": design.sha256, "application_hashes": application}
        if synthetic is not None:
            job["synthetic"] = synthetic[job["scenario_id"]]
        record = None
        try:
            if application_identity(repository) != application or isolation.harness_identity(repository) != manifest.harness_hashes:
                raise RunnerError("application or harness changed during run")
            context = isolation.prepare_worker_context(repository, policy, run_id=run_id, worker_id=worker_id,
                                                       request_sha256=sha(job))
            record = supervise(repository, job, context, timeout=timeout)
            if application_identity(repository) != application or isolation.harness_identity(repository) != manifest.harness_hashes:
                raise RunnerError("application or harness changed while worker was executing")
            observation = observations_from_worker(record, design.dataset["fixtures"], s.digest(environment), s.digest(protocol))
        except Exception as error:
            if record is None:
                record = {"job": job, "worker_id": worker_id, "errors": [], "messages": [], "final": {}, "timed_out": False}
            record["errors"].append(type(error).__name__ + ": " + str(error))
            if getattr(error, "report", None) is not None:
                record["failed_preflight"] = error.report
            observation = s.Observations(job["scenario_id"], job["arm"], {}, harness_errors=tuple(record["errors"]),
                executed=any(m["kind"] == "invocation_start" for m in record["messages"]))
        observed[worker_id] = observation
        all_integrity.extend(message["payload"] for message in record.get("messages", []) if message["kind"] == "integrity")
        publisher.write(worker_id + ".json", {"worker": record, "observations": observation})
        if not job["primary"]:
            comparisons[job["owner"]] = (job, observation)
        else:
            if job["owner"] in comparisons:
                other_job, other = comparisons[job["owner"]]
                values = copy.deepcopy(observation.values)
                if not other.harness_errors and other.executed and "resources" in other.values:
                    values["comparison"] = {"baseline": {"scenario_id": other.scenario_id, "arm": other.arm,
                        "resource_identity": other.values["resources"]["identity"], "separately_isolated": True,
                        "configuration": {**specs[other.scenario_id]["configuration"],
                            "historical_memory_enabled": False if other_job["history_disabled"] else specs[other.scenario_id]["configuration"]["historical_memory_enabled"]},
                        "values": other.values}}
                observation = dataclasses.replace(observation, values=values)
            outcome = score_observations(engine, observation, timeout)
            outcomes.append(outcome)
            publisher.write("scored-" + worker_id + ".json", {"observations": observation, "outcome": outcome})
        if observation.harness_errors or record.get("errors") or job["primary"] and outcome.harness_errors:
            failures.append(worker_id)
            break
    for sid in primary:
        if not any(outcome.scenario_id == sid for outcome in outcomes):
            absent = s.Observations(sid, "primary", {}, executed=False)
            outcomes.append(score_observations(engine, absent, timeout))
    # Exact original integrity frames remain in each immutable worker artifact.
    metadata["observed_integrity_violations"] = [{**event, "sequence": i + 1} for i, event in enumerate(all_integrity)]
    manifest = dataclasses.replace(manifest, isolation=metadata)
    result = s.EvaluationResult(manifest, tuple(outcomes), engine.summarize(tuple(outcomes), primary_arms=primary))
    publisher.write("result.json", result)
    if baseline is not None:
        publisher.write("comparison.json", s.compare_results(baseline, result))
    publisher.finish("aborted_harness_integrity" if failures else "execution_finished")
    code = 3 if failures else (0 if all(o.full_status == s.Status.PASS for o in outcomes) else 1)
    return code, publisher.root


def main() -> int:
    parser = argparse.ArgumentParser(description="Private disposable-worker entry point")
    parser.add_argument("--worker", nargs=3, metavar=("REPOSITORY", "RUN_ID", "WORKER_ID"), required=True)
    args = parser.parse_args()
    repository, run_id, worker_id = args.worker
    repository = Path(repository).resolve()
    sys.path.insert(0, str(repository))
    return worker_main(repository, run_id, worker_id)


if __name__ == "__main__":
    raise SystemExit(main())
