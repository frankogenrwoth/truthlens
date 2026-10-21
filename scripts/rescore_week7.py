"""Rescore a complete immutable publication; never start evaluation workers.

The result retains the original execution manifest. rescore.json separately
identifies this scoring operation and pins its code and all input publications.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from scripts import week7_scoring as s
from scripts.evaluate_week7 import load_design
from scripts.week7_runner import Publisher, RunnerError, score_observations


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit_publication(directory: Path) -> dict[str, str]:
    """Check every published byte, not only result.json; reject extra files."""
    index = read_json(directory / "COMPLETE.json")
    if index.get("publication_status") != "execution_finished":
        raise RunnerError("source publication did not finish execution")
    hashes = index["artifacts"]
    if not isinstance(hashes, dict) or not {"owner.json", "run.json", "result.json"} <= hashes.keys():
        raise RunnerError("incomplete publication index")
    for name, expected in hashes.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.json", name):
            raise RunnerError("invalid indexed artifact name")
        path = directory / name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RunnerError("publication hash mismatch: " + name)
    if {p.name for p in directory.iterdir()} != set(hashes) | {"COMPLETE.json"}:
        raise RunnerError("publication contains unindexed artifacts")
    return {**hashes, "COMPLETE.json": hashlib.sha256((directory / "COMPLETE.json").read_bytes()).hexdigest()}


def verified_observations(directory: Path, original, design):
    """Bind each scored observation back to raw worker frames and paired arm."""
    scenarios = {item["id"]: item for item in design.dataset["scenarios"]}
    manifest = original.manifest
    if manifest.document_hashes != design.sha256 or manifest.fixture_hashes != {
            key: s.digest(value) for key, value in design.dataset["fixtures"].items()}:
        raise RunnerError("approved design/fixture identity differs from recorded run")
    if manifest.primary_arms != {sid: "primary" for sid in scenarios}:
        raise RunnerError("rescoring requires complete primary scenario coverage")
    if manifest.effective_configurations != {sid: item["configuration"] for sid, item in scenarios.items()}:
        raise RunnerError("recorded configurations differ from approved design")
    run = read_json(directory / "run.json")
    workers = {}
    for path in directory.glob("worker-*.json"):
        item = read_json(path)
        job = item["worker"]["job"]
        key = (job["owner"], job["scenario_id"], job["arm"])
        if key in workers:
            raise RunnerError("duplicate worker identity")
        if job["document_hashes"] != design.sha256 or job["application_hashes"] != manifest.application_hashes:
            raise RunnerError("worker execution identity differs from manifest")
        if item["worker"]["errors"] or item["worker"]["timed_out"] or item["observations"]["harness_errors"]:
            raise RunnerError("worker has unresolved execution errors")
        workers[key] = (path.name, item)
    if set(workers) != {(j["owner"], j["scenario_id"], j["arm"]) for j in run["jobs"]}:
        raise RunnerError("worker inventory differs from planned jobs")
    arms = {arm.scenario_id: arm for arm in original.arms}
    if set(arms) != set(scenarios) or len(original.arms) != len(scenarios):
        raise RunnerError("result scenario inventory is incomplete")
    observations = {}
    for path in directory.glob("scored-worker-*.json"):
        item = read_json(path)
        obs = s.observations_from_dict(item["observations"])
        sid = obs.scenario_id
        if sid not in arms or sid in observations or obs.arm != "primary" or not obs.executed or obs.harness_errors:
            raise RunnerError("invalid/duplicate scored observation identity")
        if item["outcome"] != s.plain(arms[sid]) or obs.output_sha256 != arms[sid].observation_reference.sha256:
            raise RunnerError("scored observation/outcome differs from published result")
        name, raw = workers[(sid, sid, "primary")]
        if path.name != "scored-" + name:
            raise RunnerError("scored artifact does not belong to primary worker")
        expected = copy.deepcopy(raw["observations"])
        auxiliary = [item for (owner, _, arm), (_, item) in workers.items() if owner == sid and arm == "comparison"]
        if auxiliary:
            if len(auxiliary) != 1:
                raise RunnerError("ambiguous comparison observation")
            other = auxiliary[0]["observations"]
            job = auxiliary[0]["worker"]["job"]
            expected["values"]["comparison"] = {"baseline": {
                "scenario_id": other["scenario_id"], "arm": other["arm"],
                "resource_identity": other["values"]["resources"]["identity"], "separately_isolated": True,
                "configuration": {**scenarios[other["scenario_id"]]["configuration"],
                    "historical_memory_enabled": False if job["history_disabled"] else scenarios[other["scenario_id"]]["configuration"]["historical_memory_enabled"]},
                "values": other["values"]}}
        if item["observations"] != expected:
            raise RunnerError("scored observations differ from original worker/paired arm")
        frames = [m["payload"] for m in raw["worker"]["messages"] if m["kind"] == "observation"]
        if s.plain(obs.events) != frames or obs.source_hashes != manifest.fixture_hashes:
            raise RunnerError("raw event/source identity mismatch")
        if arms[sid].semantic_reviews:
            raise RunnerError("this minimal rescorer does not import semantic reviews")
        observations[sid] = (path.name, obs)
    if set(observations) != set(scenarios):
        raise RunnerError("missing scored scenario observations")
    return observations


def rescore(source: Path, baseline: Path, destination: Path, run_id: str):
    repository = Path(__file__).resolve().parents[1]
    source, baseline = source.resolve(), baseline.resolve()
    source_hashes, baseline_hashes = audit_publication(source), audit_publication(baseline)
    original = s.result_from_dict(read_json(source / "result.json"))
    before = s.result_from_dict(read_json(baseline / "result.json"))
    if before.manifest.role != "baseline" or original.manifest.baseline_run_id != before.manifest.run_id:
        raise RunnerError("source does not link the supplied baseline")
    design = load_design()
    if before.manifest.document_hashes != design.sha256 or before.manifest.fixture_hashes != original.manifest.fixture_hashes:
        raise RunnerError("baseline design/fixture identity mismatch")
    observations = verified_observations(source, original, design)
    engine = s.ScoringEngine(design)
    outcomes = tuple(score_observations(engine, observations[sid][1],
        original.manifest.timing_protocol["watchdog_seconds"]) for sid in engine.scenarios)
    if any(arm.harness_errors or any(c.status == s.Status.HARNESS_ERROR for c in arm.assertions + arm.criteria_checks) for arm in outcomes):
        raise RunnerError("rescoring encountered unresolved harness errors; nothing published")
    result = s.EvaluationResult(original.manifest, outcomes,
        engine.summarize(outcomes, primary_arms=original.manifest.primary_arms))
    if source_hashes != audit_publication(source) or baseline_hashes != audit_publication(baseline):
        raise RunnerError("source publication changed during scoring")
    publisher = Publisher(destination, repository, run_id)
    references = {}
    for arm in outcomes:
        name, obs = observations[arm.scenario_id]
        publisher.write(name, {"observations": obs, "outcome": arm})
        references[arm.scenario_id] = {"source_artifact": name, "source_file_sha256": source_hashes[name],
            "observation_sha256": obs.output_sha256}
    publisher.write("result.json", result)
    publisher.write("comparison.json", s.compare_results(before, result))
    publisher.write("rescore.json", {
        "rescore_id": run_id, "actual_rescored_at_utc": datetime.now(timezone.utc).isoformat(),
        "operation": "score existing immutable observations; zero evaluation workers launched",
        "execution_manifest": "retained verbatim from source; describes original application execution, not this rescore",
        "source_directory": str(source), "source_hashes_before_and_after": source_hashes,
        "baseline_directory": str(baseline), "baseline_hashes_before_and_after": baseline_hashes,
        "scoring_code_hashes": {name: hashlib.sha256((repository / "scripts" / name).read_bytes()).hexdigest()
            for name in ("rescore_week7.py", "week7_scoring.py", "week7_runner.py", "evaluate_week7.py")},
        "scenario_references": references,
        "comparability_limit": "baseline scores used earlier harness/scorer; compare raw application behavior, not unexplained aggregate changes",
        "semantic_reviews_added": 0, "observations_modified": False,
        "scoring_change": "Counter of complete canonical row SHA-256 digests; preserves multiplicity, source identity and content"})
    publisher.finish("rescoring_finished")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--rescore-id", required=True)
    args = parser.parse_args()
    result = rescore(args.source, args.baseline, args.results_dir, args.rescore_id)
    for metric in (*s.METRICS, "full_scenario"):
        print(metric, s.dumps(result.metric_summaries[metric]["counts"]))
    # Publication success does not imply every scenario passed.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
