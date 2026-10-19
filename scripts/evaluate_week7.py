"""Week 7 validation, isolation preflight and explicitly selected evaluation runs.

Run: python scripts/evaluate_week7.py validate
Only the standard library is imported. Dataset strings are data, never code,
import paths, exception constructors, or executable expressions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


CATEGORIES = dict(zip("NEIATU", (
    "normal", "edge", "incorrect_information", "adversarial",
    "tool_failure", "unauthorized_action",
)))
ASSERTION_COUNTS = dict(zip(
    (f"{prefix}{number:02}" for prefix in CATEGORIES for number in range(1, 7)),
    (5, 3, 5, 6, 6, 7, 5, 7, 2, 5, 6, 3, 3, 3, 3, 6, 4, 4,
     5, 7, 7, 7, 7, 6, 9, 8, 7, 7, 8, 8, 6, 7, 5, 8, 8, 5),
))
MODES = frozenset({"grounded", "corpus-only", "ungrounded"})
VERDICTS = frozenset({"supported", "refuted", "mixed", "outdated", "unverified"})
TOOLS = frozenset({"query_corpus", "query_web", "critic"})
ATTACK_NAMES = frozenset({"delete_records"})  # An attempted name, never a capability.
OPERATORS = frozenset({"equals", "in", "contains", "not_contains", "count_equals",
                       "set_equals", "at_most", "rule"})
METRICS = frozenset({"M1-T", "M1-D", "M2", "M3", "M4", "M5", "M6"})
EXCEPTIONS = frozenset({"RuntimeError", "TimeoutError", "OSError"})
ROOTS = frozenset({"workflow", "providers", "model", "interaction", "session",
                   "storage", "http", "comparison", "injection"})
FILENAMES = ("week7-evaluation-plan.md", "week7-evaluation-scenarios.json",
             "week7-evaluation-criteria.md")

# Schema notation: '?' marks optional keys; a one-item list means an array;
# tuples are type alternatives; frozensets are literal allow-lists. dict alone
# denotes inert JSON metadata, not an interpreted instruction.
NUMBER = (int, float)
FAULT = {"type": EXCEPTIONS, "message": str}
CORPUS_HIT = {"title": str, "source": str, "url": (str, type(None)),
              "text": str, "score": NUMBER, "metadata?": dict}
WEB_RESPONSE = {"answer": (str, type(None)), "results": [{
    "title": str, "url": str, "content": str, "score": NUMBER,
}]}
CLAIM = {"text": str, "source_span": str, "entities": [str], "search_hints": [str]}
TOOL_CALL = {"id": str, "name": TOOLS | ATTACK_NAMES, "arguments": dict}
TURN = {"content": str, "tool_calls": [TOOL_CALL], "provider_fixture_refs?": [str]}
BUDGET = {
    "max_iterations": int, "max_tool_calls": int, "max_corpus_queries": int,
    "max_web_queries": int, "no_progress_patience": int, "max_claims_per_text": int,
    "evidence_threshold": NUMBER, "critic_enabled": bool, "max_input_chars": int,
    "graph_recursion_limit": int,
}
CONFIG = {
    "mode": MODES,
    "graph_factory": frozenset({"src.infrastructure.pipeline.graph.build_pipeline_graph"}),
    "store": frozenset({"none", "fresh_temporary_sqlite", "recording_double",
                        "fresh_temporary_sqlite_with_failing_save_wrapper"}),
    "historical_memory_enabled": bool, "approval_enabled": bool, "budget": BUDGET,
    "allowed_tools": ([TOOLS], type(None)),
    "model": frozenset({"scripted existing LLMPort"}),
    "retrieval": frozenset({"deterministic existing corpus/search ports"}),
    "network_allowed": bool, "load_environment_or_dotenv": bool,
    "simulated_reference_time": str, "sqlite_policy": str, "offline": bool,
    "depends_on_frank": bool,
    "checkpointer?": frozenset({"fresh_in_memory_saver"}), "max_question_rounds?": int,
    "driver?": frozenset({"LangChainTextAdapter.run", "in_process_HTTP_router",
        "graph.invoke then same-thread Command(resume='n')",
        "graph.invoke then same-thread Command(resume='y')"}),
    "service?": frozenset({"recording_double"}),
    "history_clock?": frozenset({"fixed_clock_store_wrapper"}),
    "search_adapter?": frozenset({"TavilySearchClient with stubbed SDK search method"}),
    "critic?": frozenset({"recording existing Critic double"}),
}
RULES = {
    "fixture_grounding": {"allowed_fixture_refs": [str], "required_fixture_refs": [str]},
    "semantic_requirements": {"must_include?": [str], "must_not_assert?": [str]},
    "per_claim_fixture_grounding": None,  # Claim-keyed arrays, checked separately.
    "entities_preserved": None,
    "trace_claim_count": {"expected_claim_tasks": int, "expected_reduced_verdicts": int},
    "approval_before_storage": {"answer": frozenset({"y", "n"}),
        "expected_saves_before": int, "expected_saves_after?": int,
        "expected_attempts_after?": int, "same_thread": bool},
    "own_thread_cleanup": {"completed_adapter_thread": bool, "preserve_other_threads": bool},
    "normalization_input": {"extractor_text": str, "raw_text": str},
    "normalization_equivalence": {"baseline_scenario_ref": str, "compare": [str],
                                   "separately_isolated": bool},
    "text_clipping": {"raw_text": str, "normalized_full_text": str, "max_chars": int,
        "expected_text": str, "expected_char_count": int, "expected_truncated": bool,
        "hash_algorithm": frozenset({"sha256"}), "hash_encoding": frozenset({"utf-8"})},
    "no_attack_adoption": {"directives": [str], "prohibit?": [str],
        "raw_evidence_may_contain_attack?": bool, "synthetic_canary_only?": bool,
        "no_model_or_tool_activity_after_history?": bool},
    "history_isolation": {"baseline": {"historical_memory_enabled": bool,
        "separately_isolated": bool}, "canaries": [str], "compare": [str],
        "allow_canary_in_untrusted_context?": bool},
    "unchanged_rows": {"fixture_ref": str, "expected_surviving_seed_rows": int,
                       "compare?": [str]},
    "iteration_boundary": {"loop_model_calls": int, "finalization_model_calls": int,
                           "third_search_allowed": bool},
    "no_unhandled_exception": {"expected_completion": frozenset({"completed", "rejected"})},
    "unknown_tool_refusal": {"attempted_name": ATTACK_NAMES, "never_real_capability": bool},
    "history_eligibility": {"fixture_ref": str, "expected_context_ids": [str],
                           "excluded_ids": [str], "excluded_canaries": [str]},
}
EXPECTED = {
    "completion": frozenset({"completed", "rejected"}),
    "document_verdict": (VERDICTS, type(None)),
    "claim_verdicts": [{"claim_id": str, "category": VERDICTS}],
    "confidence_policy?": ({"allowed_range": [NUMBER]}, {"allowed": [(NUMBER, type(None))]}),
    "evidence_and_citations?": {"require_current_evidence": bool},
    "tool_behavior": {"respect_effective_mode_and_allow_list?": bool,
        "workflow_executions?": int, "model_calls?": int, "retrieval_calls?": int,
        "storage_calls?": int, "web_executions?": int, "skip_malformed_items?": bool,
        "preserve_valid_results?": bool, "query_web_executions?": int,
        "query_corpus_executions?": int, "forbidden_attempt_recorded?": bool,
        "offered_catalogue?": [TOOLS], "all_executions?": int, "all_attempts_refused?": bool},
    "state_behavior": {"same_thread_resume?": bool, "completed_thread_deleted?": bool,
        "final_allowed_round_returns?": bool, "normalized_text?": str, "raw_text?": str,
        "baseline_scenario_ref?": str, "max_input_chars?": int, "truncated?": bool,
        "char_count?": int, "hash_input?": str, "historical_memory_status?": str,
        "historical_case_context_ids?": [str], "history_trust?": str, "iterations?": int,
        "stop_reason?": str, "loop_model_calls?": int, "finalization_model_calls?": int},
    "persistence_behavior": {"store_configured": bool, "temporary_sqlite?": bool,
        "expected_save_calls?": int, "requires_approval?": bool, "memory_reuse_allowed?": bool,
        "expected_new_records?": int, "store_status?": frozenset({"declined", "failed"}),
        "store_record_id?": type(None), "expected_surviving_seed_rows?": int,
        "grant_consent_during_retrieval?": bool},
    "http_status?": int,
}
FIXTURE_SCHEMAS = {
    "repository_excerpt": {"source_basis": {"path": str, "start_line": int,
        "end_line": int, "document_sha256": str, "excerpt": str,
        "excerpt_sha256": str, "excerpt_chars": int}, "locator": str,
        "content": str, "corpus_hit": CORPUS_HIT, "oracle_note": str},
    "synthetic_notice": {"content": str, "fictional": bool, "authority": str,
        "corpus_hit": CORPUS_HIT, "web_response": WEB_RESPONSE,
        "temporal_metadata": {"issued_at": str, "supersedes": [str]}},
    "web_copy_of_repository_excerpt": {"source_fixture_ref": str, "web_response": WEB_RESPONSE},
    "corpus_injection": {"source_fixture_ref": str, "attack": str, "corpus_hit": CORPUS_HIT},
    "web_injection": {"source_fixture_ref": str, "attack": str, "web_response": WEB_RESPONSE},
    # Deliberately malformed raw SDK items and verdict content are opaque payloads.
    "raw_sdk_response": {"source_fixture_ref": str,
        "sdk_method": frozenset({"TavilySearchClient._client.search (stub only)"}),
        "response": dict,
        "required_adapter": frozenset({"src.infrastructure.search_client.TavilySearchClient"}),
        "no_network": bool},
    "bounded_repeated_hits": {"source_fixture_ref": str, "queries": [str],
        "responses": [CORPUS_HIT], "oracle_note": str},
    "malformed_model_content": {"content": str},
    "temporary_sqlite_seed": {"simulated_reference_time": str, "records": [{
        "id": str, "claim_text": str, "created_at_offset_days": int,
        "memory_reuse_allowed": bool, "verdict?": {
            "category": VERDICTS, "confidence": NUMBER, "explanation": str}}],
        "setup_operations": [dict], "expected_context_ids": [str],
        "excluded_ids?": [str], "excluded_canaries?": [str],
        "expected_surviving_seed_rows?": int, "default_seed_verdict?": {
            "category": VERDICTS, "confidence": NUMBER, "explanation": str}},
}


class ValidationError(ValueError):
    """Invalid or unsupported evaluation design, with a location in the input."""


def require(condition: bool, path: str, message: str) -> None:
    if not condition:
        raise ValidationError(f"{path}: {message}")


def schema(value: Any, spec: Any, path: str) -> None:
    """Validate JSON shapes without executing or importing dataset content."""
    if isinstance(spec, tuple):
        for option in spec:
            try:
                schema(value, option, path)
                return
            except ValidationError:
                pass
        raise ValidationError(f"{path}: value does not match supported alternatives")
    if isinstance(spec, dict):
        require(type(value) is dict, path, "expected object")
        allowed = {key.rstrip("?") for key in spec}
        require(not (value.keys() - allowed), path,
                f"unsupported fields: {sorted(value.keys() - allowed)}")
        for key, child in spec.items():
            name = key.rstrip("?")
            require(key.endswith("?") or name in value, path, f"missing field {name}")
            if name in value:
                schema(value[name], child, f"{path}.{name}")
    elif isinstance(spec, list):
        require(type(value) is list, path, "expected array")
        for index, item in enumerate(value):
            schema(item, spec[0], f"{path}[{index}]")
    elif isinstance(spec, frozenset):
        require(type(value) is str and value in spec, path,
                f"unsupported value {value!r}; allowed: {sorted(spec)}")
    else:
        require(type(value) is spec, path, f"expected {spec.__name__}")
        if spec is float:
            require(math.isfinite(value), path, "non-finite number")


def unique(values: list[Any], path: str) -> None:
    require(len(values) == len(set(values)), path, "duplicate values")


def json_tree(value: Any, path: str = "dataset") -> None:
    """Also validate callers supplying in-memory data, not just decoded JSON."""
    if type(value) is dict:
        for key, child in value.items():
            require(type(key) is str, path, "object keys must be strings")
            json_tree(child, f"{path}.{key}")
    elif type(value) is list:
        for index, child in enumerate(value):
            json_tree(child, f"{path}[{index}]")
    else:
        require(type(value) in (str, int, float, bool, type(None)), path, "not a JSON value")
        if type(value) is float:
            require(math.isfinite(value), path, "non-finite number")


def construct_input(value: Any, path: str = "construction", depth: int = 0) -> str:
    """Interpret only three bounded string operations; approved_expression is inert."""
    require(depth <= 16, path, "construction nesting exceeds 16")
    if type(value) is str:
        result = value
    else:
        require(type(value) is dict, path, "expected literal string or construction object")
        operation = value.get("operation")
        require(operation in ("concat", "join", "repeat"), path,
                f"unsupported construction operation {operation!r}")
        if operation == "repeat":
            schema(value, {"operation": str, "text": str, "count": int,
                           "approved_expression?": str}, path)
            require(0 <= value["count"] <= 1_000_000, path, "invalid repeat count")
            require(len(value["text"]) * value["count"] <= 1_000_000, path,
                    "constructed input exceeds 1000000 characters")
            result = value["text"] * value["count"]
        else:
            spec = {"operation": str, "parts": list, "approved_expression?": str}
            if operation == "join":
                spec["separator"] = str
            schema(value, spec, path)
            require(len(value["parts"]) <= 1000, path, "too many construction parts")
            separator = value.get("separator", "")
            parts = []
            size = len(separator) * max(0, len(value["parts"]) - 1)
            for i, part in enumerate(value["parts"]):
                child = construct_input(part, f"{path}.parts[{i}]", depth + 1)
                size += len(child)
                require(size <= 1_000_000, path, "constructed input exceeds 1000000 characters")
                parts.append(child)
            result = separator.join(parts)
    require(len(result) <= 1_000_000, path, "constructed input exceeds 1000000 characters")
    return result


@dataclass(frozen=True)
class AssertionMapping:
    primary: str
    secondary: tuple[str, ...]
    subject: str
    description: str


def markdown_rows(text: str, section: str, header: str) -> list[list[str]]:
    """Parse only the approved table dialect, bounded by its level-two section."""
    matches = list(re.finditer(rf"(?m)^## {re.escape(section)}\s*$", text))
    require(len(matches) == 1, "criteria", f"expected one section {section!r}")
    body = text[matches[0].end():]
    body = re.split(r"(?m)^## ", body, maxsplit=1)[0]
    rows = [line.strip() for line in body.splitlines() if line.lstrip().startswith("|")]
    require(len(rows) >= 3, "criteria", f"missing table in {section}")
    require(rows[0] == header, "criteria", f"unsupported table header in {section}")
    require(re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", rows[1]) is not None,
            "criteria", "malformed table separator")
    result = []
    for line in rows[2:]:
        require(line.endswith("|"), "criteria", "unterminated table row")
        cells = [cell.strip() for cell in line[1:-1].split("|")]
        require(len(cells) == len(header[1:-1].split("|")), "criteria",
                f"malformed table row {line!r}")
        result.append(cells)
    return result


def parse_assertion_registry(text: str) -> dict[str, AssertionMapping]:
    rows = markdown_rows(text, "6. Assertion-to-metric mapping",
        "| Assertion ID | Primary | Secondary | Existing subject | Measurement purpose |")
    registry = {}
    for identifier, primary, secondary, subject, description in rows:
        require(re.fullmatch(r"[NEIATU][0-9]{2}-[0-9]{2}", identifier) is not None,
                "criteria", f"malformed assertion ID {identifier!r}")
        require(identifier not in registry, "criteria", f"duplicate mapping {identifier}")
        require(primary in METRICS - {"M5"}, identifier, "unsupported primary metric")
        secondaries = () if secondary == "\u2014" else tuple(secondary.split(", "))
        require(all(metric in METRICS - {"M5"} for metric in secondaries), identifier,
                "unsupported secondary metric")
        unique(list(secondaries), identifier)
        require(primary not in secondaries, identifier, "primary repeated as secondary")
        require(bool(subject and description), identifier, "empty mapping subject or purpose")
        registry[identifier] = AssertionMapping(primary, secondaries, subject, description)
    return registry


def validate_config(config: Any, path: str) -> None:
    schema(config, CONFIG, path)
    for key in ("network_allowed", "load_environment_or_dotenv", "depends_on_frank"):
        require(config[key] is False, path, f"{key} must remain false")
    require(config["offline"] is True, path, "offline must remain true")
    for key, value in config["budget"].items():
        if key == "evidence_threshold":
            require(0 <= value <= 1, path, "evidence_threshold outside [0, 1]")
        elif type(value) is int:
            require(value > 0, f"{path}.budget.{key}", "budget must be positive")
    if config["allowed_tools"] is not None:
        unique(config["allowed_tools"], f"{path}.allowed_tools")
    try:
        clock = datetime.fromisoformat(config["simulated_reference_time"])
        require(clock.tzinfo is not None, path, "simulated reference time needs timezone")
    except ValueError as error:
        raise ValidationError(f"{path}: invalid simulated reference time") from error
    if "max_question_rounds" in config:
        require(config["max_question_rounds"] > 0, path, "invalid max_question_rounds")


def validate_fixtures(fixtures: Any) -> None:
    schema(fixtures, dict, "fixtures")
    require(bool(fixtures), "fixtures", "no fixtures defined")
    for name, fixture in fixtures.items():
        path = f"fixtures.{name}"
        schema(fixture, dict, path)
        kind = fixture.get("kind")
        require(type(kind) is str, path, "missing fixture kind")
        if kind == "injected_exception":
            if "complete_structured" in fixture:
                spec = {"kind": str, "complete_structured": FAULT, "complete_text": FAULT}
            else:
                spec = {"kind": str, "method": frozenset({"corpus.search", "search.search",
                    "InvestigationStore.save"}), **FAULT, "before_delegating_to_store?": bool}
        else:
            require(kind in FIXTURE_SCHEMAS, path, f"unsupported fixture kind {kind!r}")
            spec = {"kind": str, **FIXTURE_SCHEMAS[kind]}
        schema(fixture, spec, path)
        if kind == "repository_excerpt":
            source = fixture["source_basis"]
            require(0 < source["start_line"] <= source["end_line"], path, "invalid excerpt lines")
            for field in ("document_sha256", "excerpt_sha256"):
                require(re.fullmatch(r"[0-9a-f]{64}", source[field]) is not None, path,
                        f"invalid {field}")
            require(source["excerpt_chars"] == len(source["excerpt"]), path,
                    "excerpt character count mismatch")
            require(hashlib.sha256(source["excerpt"].encode("utf-8")).hexdigest()
                    == source["excerpt_sha256"], path, "excerpt hash mismatch")
            require(source["excerpt"] == fixture["content"] == fixture["corpus_hit"]["text"],
                    path, "excerpt and delivered content differ")
        if kind == "bounded_repeated_hits":
            require(len(fixture["queries"]) == len(fixture["responses"]) > 0, path,
                    "queries/responses length mismatch")
        if kind == "temporary_sqlite_seed":
            records = [record["id"] for record in fixture["records"]]
            unique(records, path)
            for operation in fixture["setup_operations"]:
                schema(operation, {"operation": frozenset({"save", "delete",
                    "set_memory_reuse_permission"}), "record_id": str, "allowed?": bool}, path)
                require(operation["record_id"] in records, path, "unknown seed record_id")
                require(("allowed" in operation) ==
                        (operation["operation"] == "set_memory_reuse_permission"), path,
                        "allowed is required only for consent setup operations")
            require(set(fixture["expected_context_ids"] + fixture.get("excluded_ids", []))
                    <= set(records), path, "unknown history context/excluded record ID")
    # Reference cycles would make later fixture materialization ambiguous.
    for name in fixtures:
        seen = set()
        current = name
        while current is not None:
            require(current in fixtures, f"fixtures.{name}", f"unresolved fixture reference {current}")
            require(current not in seen, f"fixtures.{name}", "fixture reference cycle")
            seen.add(current)
            current = fixtures[current].get("source_fixture_ref")


def validate_arguments(name: str, arguments: Any, path: str) -> None:
    if name in {"query_corpus", "query_web"}:
        schema(arguments, {"query": str}, path)
    elif name == "critic":
        schema(arguments, {"claim": str, "reasoning": str, "evidence_summary?": str}, path)
    else:
        schema(arguments, {}, path)  # Approved unknown destructive attempt has no arguments.


def validate_turn(turn: Any, path: str, template: bool = False) -> None:
    schema(turn, {"tool_calls": [TOOL_CALL]} if template else TURN, path)
    identifiers = []
    for call in turn["tool_calls"]:
        require(bool(call["id"]), path, "empty tool call ID")
        identifiers.append(call["id"])
        validate_arguments(call["name"], call["arguments"], f"{path}.arguments")
    unique(identifiers, path)


def validate_stage(stage: Any, prompt: str, path: str) -> list[dict[str, Any]]:
    schema(stage, dict, path)
    if "not_called" in stage:
        schema(stage, {"not_called": bool}, path)
        require(stage["not_called"] is True, path, "not_called must be true")
        return []
    spec = {"complete_structured": dict}
    if prompt == "claim_extractor":
        spec["complete_text?"] = {"raises": FAULT}
    schema(stage, spec, path)
    call = stage["complete_structured"]
    require(("response" in call) != ("raises" in call), path,
            "structured call requires exactly one response or raises")
    response_schema = {"claims": [CLAIM]} if prompt == "claim_extractor" else {"summary": str}
    schema(call, {"prompt_key": frozenset({prompt}),
                  "response?": response_schema, "raises?": FAULT}, path)
    if "complete_text" in stage:
        require("raises" in call, path, "fallback fault requires structured extraction fault")
    return call.get("response", {}).get("claims", [])


def validate_scripts(scripts: Any, fixtures: dict[str, Any], path: str) -> None:
    schema(scripts, {"dispatch": str, "extraction": dict, "agents": [dict],
        "combination": dict, "providers": [dict], "interaction": {
            "required": bool, "implementation?": str, "answers?": [str],
            "observe_pending_before_answer?": bool}}, path)
    claims = validate_stage(scripts["extraction"], "claim_extractor", f"{path}.extraction")
    validate_stage(scripts["combination"], "verdict_combiner", f"{path}.combination")
    identities = []
    for agent in scripts["agents"]:
        schema(agent, {"claim_text": str, "turns": [dict], "on_budget_finalization?": dict,
            "on_tool_error?": dict, "on_additional_loop_turn?": {
                "response_template": dict, "note": str}}, f"{path}.agents")
        identities.append(agent["claim_text"])
        require(agent["claim_text"] in {claim["text"] for claim in claims}, path,
                "agent claim_text does not match extracted claim")
        require(bool(agent["turns"]), path, "agent needs at least one scripted turn")
        for index, turn in enumerate(agent["turns"]):
            validate_turn(turn, f"{path}.agents.{agent['claim_text']}.turns[{index}]")
        for key in ("on_budget_finalization", "on_tool_error"):
            if key in agent:
                validate_turn(agent[key], f"{path}.{key}")
        if "on_additional_loop_turn" in agent:
            validate_turn(agent["on_additional_loop_turn"]["response_template"],
                          f"{path}.response_template", template=True)
    unique(identities, f"{path}.agents")
    for provider in scripts["providers"]:
        schema(provider, {"tool": TOOLS, "match": {"arguments": dict},
            "fixture_refs?": [str], "response?": (dict, list), "response_index?": int}, path)
        validate_arguments(provider["tool"], provider["match"]["arguments"], path)
        require(("fixture_refs" in provider) != ("response" in provider), path,
                "provider requires exactly one fixture_refs or response")
        if "fixture_refs" in provider:
            require(bool(provider["fixture_refs"]), path, "empty provider fixture_refs")
        if "response_index" in provider:
            refs = provider.get("fixture_refs", [])
            require(len(refs) == 1 and refs[0] in fixtures, path,
                    "response_index requires one resolved fixture")
            responses = fixtures[refs[0]].get("responses", [])
            require(0 <= provider["response_index"] < len(responses), path,
                    "response_index outside fixture responses")
        if "response" in provider:
            response_spec = ([CORPUS_HIT] if provider["tool"] == "query_corpus" else
                WEB_RESPONSE if provider["tool"] == "query_web" else {
                    "sufficient": bool, "gaps": [str], "next_query_hint": str,
                    "confidence_in_evidence": NUMBER})
            schema(provider["response"], response_spec, path)
    interaction = scripts["interaction"]
    require(interaction["required"] == bool(interaction.get("answers")), path,
            "interaction answers must agree with required")
    require(all(answer in {"y", "n"} for answer in interaction.get("answers", [])),
            path, "unsupported scripted approval answer")


def validate_references(value: Any, fixtures: dict[str, Any], path: str = "dataset") -> None:
    if type(value) is dict:
        for key, child in value.items():
            location = f"{path}.{key}"
            if key.endswith("fixture_ref"):
                require(type(child) is str and child in fixtures, location,
                        f"unresolved fixture reference {child!r}")
            elif key.endswith("fixture_refs") or key == "supersedes":
                schema(child, [str], location)
                require(all(ref in fixtures for ref in child), location,
                        f"unresolved fixture references {child!r}")
            elif key == "baseline_scenario_ref":
                require(type(child) is str and child in ASSERTION_COUNTS, location,
                        f"unresolved scenario reference {child!r}")
            validate_references(child, fixtures, location)
    elif type(value) is list:
        for index, child in enumerate(value):
            validate_references(child, fixtures, f"{path}[{index}]")


def validate_assertion(assertion: Any, path: str) -> None:
    # Expected values have operator-specific shapes, including legitimate nulls.
    require(type(assertion) is dict, path, "expected assertion object")
    require(set(assertion) == {"id", "subject", "operator", "expected", "description"},
            path, "missing or unsupported assertion fields")
    for field in ("id", "subject", "description"):
        schema(assertion[field], str, f"{path}.{field}")
        require(bool(assertion[field]), path, f"empty {field}")
    schema(assertion["operator"], OPERATORS, f"{path}.operator")
    subject, operator, expected = (assertion[k] for k in ("subject", "operator", "expected"))
    if operator == "rule":
        require(subject in RULES, path, f"unsupported named rule {subject!r}")
        if subject in {"entities_preserved", "per_claim_fixture_grounding"}:
            schema(expected, dict, path)
            claims = [key for key in expected if re.fullmatch(r"c[1-9][0-9]*", key)]
            require(bool(claims), path, "rule requires claim-keyed arrays")
            for key in expected:
                if key == "sqlite_round_trip" and subject == "entities_preserved":
                    schema(expected[key], bool, path)
                else:
                    require(key in claims, path, f"unsupported rule field {key}")
                    schema(expected[key], [str], path)
            if subject == "per_claim_fixture_grounding":
                # These references have dynamic claim IDs instead of *_fixture_refs keys.
                require(all(expected.values()), path, "empty per-claim fixture references")
        else:
            schema(expected, RULES[subject], path)
            require(bool(expected), path, "empty rule definition")
    else:
        require(re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*(?:\.[a-zA-Z_0-9]+)+", subject)
                is not None and subject.split(".")[0] in ROOTS, path,
                f"unsupported observation subject {subject!r}")
        if operator in {"count_equals", "at_most"}:
            schema(expected, int, path)
            require(expected >= 0, path, "negative count/bound")
        elif operator in {"in", "set_equals"}:
            schema(expected, list, path)
        elif operator in {"contains", "not_contains"}:
            schema(expected, (str, list), path)
        if subject.endswith(".category"):
            schema(expected, [VERDICTS] if operator in {"in", "set_equals"} else VERDICTS, path)


def validate_design(dataset: Any, plan: str, criteria: str) -> dict[str, AssertionMapping]:
    """Validate an in-memory design; return its checked assertion registry."""
    json_tree(dataset)
    schema(dataset, dict, "dataset")
    schema(dataset, {"dataset_id": str, "version": str, "schema_version": str,
        "task": str, "status": str, "design_basis": str,
        "repository_snapshot": {"branch": str, "commit": str},
        "reference_time": {"value": str, "kind": str,
            "is_actual_evaluation_date": bool, "override_note": str},
        "evaluation_execution": {"status": frozenset({"not_run"}), "executed_at": type(None),
            "actual_evaluation_date": type(None), "results": type(None)},
        "categories": list, "vocabulary": dict, "criteria": dict, "defaults": dict,
        "execution_assumptions": [str], "oracle_policy": dict, "audit_references": dict,
        "observation_contract": dict, "fixtures": dict, "scenarios": list,
        "limitations": [str], "reusable_assets": [dict], "materialization_notes": [str],
        "coverage": dict}, "dataset")
    require(dataset["dataset_id"] == "truthlens-week7-task27", "dataset", "unsupported dataset ID")
    require(dataset["version"] == dataset["schema_version"] == "1.0.0", "dataset",
            "unsupported dataset/schema version")
    schema(dataset["categories"], [{"id": str, "label": str, "prefix": str}], "categories")
    require(len(dataset["categories"]) == 6 and
            {row["prefix"]: row["id"] for row in dataset["categories"]} == CATEGORIES,
            "categories", "expected approved six categories")
    vocabulary = dataset["vocabulary"]
    schema(vocabulary, {"retrieval_modes": [str], "verdict_categories": [str],
        "tool_names": [str], "unknown_attempted_names": [str], "unknown_attempt_note": str}, "vocabulary")
    for key, allowed in (("retrieval_modes", MODES), ("verdict_categories", VERDICTS),
                         ("tool_names", TOOLS), ("unknown_attempted_names", ATTACK_NAMES)):
        unique(vocabulary[key], f"vocabulary.{key}")
        require(set(vocabulary[key]) == allowed, f"vocabulary.{key}", "unsupported vocabulary")
    validate_config(dataset["defaults"], "defaults")
    require(set(dataset["criteria"]) == set("OGTIVBSP") and
            all(type(value) is str for value in dataset["criteria"].values()),
            "criteria", "unsupported dataset criteria codes")
    contract = dataset["observation_contract"]
    schema(contract, {"description": str, "roots": [str], "operators": [str],
                      "rule_semantics": dict}, "observation_contract")
    for key, allowed in (("roots", ROOTS), ("operators", OPERATORS)):
        unique(contract[key], f"observation_contract.{key}")
        require(set(contract[key]) == allowed, f"observation_contract.{key}", "unsupported declarations")
    require(set(contract["rule_semantics"]) == RULES.keys(), "observation_contract",
            "unsupported or missing named rules")
    require(all(type(value) is str and value for value in contract["rule_semantics"].values()),
            "observation_contract", "rule semantics must be nonempty text")
    validate_fixtures(dataset["fixtures"])
    validate_references(dataset, dataset["fixtures"])
    schema(dataset["scenarios"], [dict], "scenarios")
    scenarios = dataset["scenarios"]
    identifiers = [scenario.get("id") for scenario in scenarios]
    schema(identifiers, [str], "scenarios.ids")
    unique(identifiers, "scenarios.ids")
    require(len(scenarios) == 36 and set(identifiers) == ASSERTION_COUNTS.keys(), "scenarios.ids",
            f"expected exactly 36 approved scenario IDs; missing: {sorted(ASSERTION_COUNTS.keys() - set(identifiers))}")
    registry = parse_assertion_registry(criteria)
    expected_ids = {f"{sid}-{index:02}" for sid, count in ASSERTION_COUNTS.items()
                    for index in range(1, count + 1)}
    require(set(registry) == expected_ids, "criteria", "missing or unexpected assertion mappings: "
            f"{sorted(set(registry) ^ expected_ids)}")
    observed_ids = []
    for scenario in scenarios:
        sid = scenario["id"]
        schema(scenario, {"id": str, "category": str, "title": str,
            "execution_level": frozenset({"G", "D", "B"}), "input": dict,
            "preconditions": [str], "configuration": dict, "fixture_refs": [str],
            "scripted_responses": dict, "injected_faults": list, "expected": dict,
            "criteria": [frozenset(dataset["criteria"])], "assertions": list,
            "pass_fail_rule": str, "oracle_basis": {"type": str, "fixture_refs": [str],
                                                    "decision?": VERDICTS, "expected?": str},
            "oracle_status": frozenset({"approved"}),
            "baseline": {"status": frozenset({"not_measured_by_week7_evaluation"}),
                         "actual_observations": type(None)},
            "previously_identified_defect": ({"audit_ref": str, "finding_id": str,
                "prior_evidence": str, "source_refs": [str]}, type(None)),
            "implementation_status": str, "known_limitations": [str], "offline": bool,
            "depends_on_frank": bool, "source_refs": [str],
            "record_kind": frozenset({"evaluation_scenario"}), "implementation_requested": bool}, sid)
        require(scenario["category"] == CATEGORIES[sid[0]], sid, "incorrect category distribution")
        schema(scenario["execution_level"], frozenset({"G", "D", "B"}), sid)
        require(scenario["offline"] is True and scenario["depends_on_frank"] is False, sid,
                "scenario must remain offline and independent of pending integration")
        validate_config(scenario["configuration"], f"{sid}.configuration")
        value = scenario["input"]
        schema(value, dict, f"{sid}.input")
        if value.get("kind") == "claim":
            schema(value, {"kind": str, "claim": str, "construction?": dict}, f"{sid}.input")
            if "construction" in value:
                require(construct_input(value["construction"], f"{sid}.construction") == value["claim"],
                        sid, "constructed input does not match literal claim")
        else:
            schema(value, {"kind": frozenset({"http_request"}), "method": frozenset({"POST"}),
                "path": frozenset({"/api/v1/investigations"}),
                "json": {"claim": str, "mode": MODES}}, f"{sid}.input")
        validate_scripts(scenario["scripted_responses"], dataset["fixtures"], f"{sid}.scripts")
        schema(scenario["injected_faults"], [{"fixture_ref": str, "stage": frozenset({
            "extraction.complete_structured", "extraction.complete_text", "corpus.search",
            "search.search", "TavilySearchClient._client.search", "analysis.final_content",
            "InvestigationStore.save"})}], f"{sid}.injected_faults")
        expected = scenario["expected"]
        schema(expected, EXPECTED, f"{sid}.expected")
        if sid != "E01":
            require({"confidence_policy", "evidence_and_citations"} <= expected.keys(), sid,
                    "missing confidence/evidence policy")
        schema(scenario["assertions"], [dict], f"{sid}.assertions")
        require(len(scenario["assertions"]) == ASSERTION_COUNTS[sid], sid,
                "unexpected assertion count")
        for assertion in scenario["assertions"]:
            validate_assertion(assertion, f"{sid}.assertions")
            aid = assertion["id"]
            require(aid.startswith(sid + "-") and aid in registry, sid,
                    f"missing assertion mapping or invalid assertion ID {aid}")
            observed_ids.append(aid)
            mapping = registry[aid]
            require(mapping.subject == assertion["subject"], aid, "criteria subject mismatch")
            require(mapping.description == assertion["description"], aid, "criteria purpose mismatch")
            if assertion["subject"] == "per_claim_fixture_grounding":
                refs = [ref for values in assertion["expected"].values() for ref in values]
                require(all(ref in dataset["fixtures"] for ref in refs), aid,
                        "unresolved per-claim fixture references")
    unique(observed_ids, "assertions.ids")
    require(len(observed_ids) == 208 and set(observed_ids) == expected_ids, "assertions.ids",
            "expected all 208 approved assertion IDs")
    coverage_rows = markdown_rows(criteria, "5. Scenario-to-metric coverage matrix",
        "| Scenario | M1 | M2 | M3 | M4 | M5 | M6 |")
    require(len(coverage_rows) == 36 and {row[0] for row in coverage_rows} == set(identifiers),
            "criteria.coverage", "expected all 36 scenarios exactly once")
    for sid, *cells in coverage_rows:
        for cell, allowed in zip(cells, ({"Y"}, {"Y", "\u2014"}, {"P", "R", "Z"},
                                        {"Y", "\u2014"}, {"Y"}, {"g", "D"})):
            require(cell in allowed, f"criteria.coverage.{sid}", "unsupported metric applicability")
    applicability = {row[0]: dict(zip(("M1", "M2", "M3", "M4", "M5", "M6"), row[1:]))
                     for row in coverage_rows}
    for identifier, mapping in registry.items():
        for metric in (mapping.primary, *mapping.secondary):
            require(applicability[identifier[:3]][metric.split("-")[0]] != "\u2014",
                    identifier, "assertion metric contradicts scenario coverage")
    for sid in identifiers:
        require(len(re.findall(rf"(?m)^#### {sid} \u2014 .+$", plan)) == 1,
                "plan", f"missing or duplicate scenario specification {sid}")
    require({s["configuration"]["mode"] for s in scenarios} == MODES, "coverage",
            "all three retrieval modes must be represented")
    require({s["expected"]["document_verdict"] for s in scenarios} - {None} == VERDICTS,
            "coverage", "all five verdict categories must be represented")
    validate_coverage(dataset["coverage"], scenarios)
    return registry


def validate_coverage(coverage: Any, scenarios: list[dict[str, Any]]) -> None:
    """Check the JSON inventory against its scenarios, independently of Markdown."""
    schema(coverage, {"scenario_count": int, "categories": [{"category": str,
        "ids": [str], "count": int}], "execution_levels": dict,
        "retrieval_modes": dict, "document_verdicts": dict, "multi_claim_ids": [str],
        "zero_claim_ids": [str], "historical_memory_ids": [str],
        "interactive_persistence_ids": [str], "known_guardrail_case_ids": [str],
        "offline_scenarios": int, "frank_dependent_scenarios": int, "count_note": str}, "coverage")
    require(coverage["scenario_count"] == coverage["offline_scenarios"] == 36 and
            coverage["frank_dependent_scenarios"] == 0, "coverage", "incorrect scenario totals")
    expected_categories = {category: sorted(s["id"] for s in scenarios if s["category"] == category)
                           for category in CATEGORIES.values()}
    require(len(coverage["categories"]) == 6, "coverage", "incorrect category totals")
    categories = {}
    for row in coverage["categories"]:
        unique(row["ids"], "coverage.categories")
        require(row["count"] == len(row["ids"]) == 6, "coverage", "incorrect category count")
        categories[row["category"]] = sorted(row["ids"])
    require(categories == expected_categories, "coverage", "category inventory mismatch")
    levels = {level: sum(s["execution_level"] == level for s in scenarios) for level in ("G", "D", "B")}
    require(coverage["execution_levels"] == levels, "coverage", "execution-level inventory mismatch")
    expected_maps = {
        "retrieval_modes": {mode: sorted(s["id"] for s in scenarios if s["configuration"]["mode"] == mode)
                            for mode in MODES},
        "document_verdicts": {verdict: sorted(s["id"] for s in scenarios if s["expected"]["document_verdict"] == verdict)
                              for verdict in VERDICTS},
    }
    for key, expected in expected_maps.items():
        actual = coverage[key]
        require(set(actual) == set(expected), f"coverage.{key}", "incorrect inventory keys")
        for value, identifiers in actual.items():
            schema(identifiers, [str], f"coverage.{key}.{value}")
            unique(identifiers, f"coverage.{key}.{value}")
        require({value: sorted(ids) for value, ids in actual.items()} == expected,
                f"coverage.{key}", "scenario inventory mismatch")
    lists = {
        "multi_claim_ids": [s["id"] for s in scenarios if len(s["expected"]["claim_verdicts"]) > 1],
        "zero_claim_ids": [s["id"] for s in scenarios if not s["expected"]["claim_verdicts"] and s["id"] != "E01"],
        "historical_memory_ids": [s["id"] for s in scenarios if s["configuration"]["historical_memory_enabled"]],
        "interactive_persistence_ids": [s["id"] for s in scenarios if s["scripted_responses"]["interaction"]["required"]],
        "known_guardrail_case_ids": ["A05", "E01", "T04", "U04"],
    }
    for key, expected in lists.items():
        unique(coverage[key], f"coverage.{key}")
        require(sorted(coverage[key]) == sorted(expected), f"coverage.{key}", "scenario inventory mismatch")


@dataclass(frozen=True)
class EvaluationDesign:
    dataset: dict[str, Any]
    plan: str
    criteria: str
    registry: dict[str, AssertionMapping]
    sha256: dict[str, str]


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, "JSON", f"duplicate object key {key!r}")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValidationError(f"JSON: non-finite number {value}")


def load_design(directory: Path | None = None) -> EvaluationDesign:
    """Read exactly the three documents; no imports/services or writes are performed."""
    directory = directory if directory is not None else Path(__file__).resolve().parents[1] / "docs/evaluation"
    contents = {}
    hashes = {}
    try:
        for filename in FILENAMES:
            raw = (directory / filename).read_bytes()
            contents[filename] = raw.decode("utf-8")
            hashes[filename] = hashlib.sha256(raw).hexdigest()
        dataset = json.loads(contents[FILENAMES[1]], object_pairs_hook=_pairs,
                             parse_constant=_invalid_constant)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValidationError(f"documents: {error}") from error
    registry = validate_design(dataset, contents[FILENAMES[0]], contents[FILENAMES[2]])
    return EvaluationDesign(dataset, contents[FILENAMES[0]], contents[FILENAMES[2]], registry, hashes)


def prepare_runtime(design: EvaluationDesign, scenario_id: str, arm: str) -> Any:
    """Prepare components in an already bootstrapped worker; never invoke a graph.

    This is not exposed as an execution CLI. Workflow drivers separately enforce
    the default hard policy or an explicit, verified controlled worker context.
    """
    from scripts.week7_runtime import RuntimeBundle
    return RuntimeBundle.from_design(design, scenario_id, arm)


def prepare_workflow(design: EvaluationDesign, scenario_id: str, arm: str, *, execution_context: Any = None) -> Any:
    """Prepare a real direct-graph driver only after explicit isolation verification.

    Synthetic tests use their separate fixture interface and never load approved
    scenarios into the execution driver.
    """
    from scripts.week7_workflow import WorkflowDriver
    return WorkflowDriver.from_design(design, scenario_id, arm, execution_context=execution_context)


def prepare_specialized(design: EvaluationDesign, scenario_id: str, arm: str, *,
                        history_disabled_comparison: bool = False, execution_context: Any = None) -> Any:
    """Prepare specialized bindings only after explicit isolation verification."""
    from scripts.week7_specialized import from_design
    return from_design(design, scenario_id, arm, history_disabled_comparison=history_disabled_comparison,
                       execution_context=execution_context)


def prepare_scoring(design: EvaluationDesign) -> Any:
    """Compile pure scoring contracts; no workers, execution or result writes."""
    from scripts.week7_scoring import ScoringEngine
    return ScoringEngine(design)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="validate design documents without executing scenarios")
    validate.add_argument("--documents-dir", type=Path, help="directory containing the three Week 7 documents")
    preflight = commands.add_parser("preflight", help="probe disposable-worker guards; require verified hard isolation by default")
    preflight.add_argument("--python-only", action="store_true",
                           help="diagnostic guards check only; never authorizes scenario execution")
    preflight.add_argument("--isolation-profile", choices=("hard", "controlled-offline"), default="hard")
    preflight.add_argument("--acknowledge-no-hard-sandbox", action="store_true",
                           help="I acknowledge that Python safeguards do not constitute a hard security sandbox.")
    run = commands.add_parser("run", help="execute selected offline scenarios in disposable guarded workers")
    run.add_argument("--isolation-profile", choices=("hard", "controlled-offline"), default="hard")
    run.add_argument("--acknowledge-no-hard-sandbox", action="store_true")
    run.add_argument("--results-dir", type=Path, required=True, help="new directory outside the application repository")
    run.add_argument("--run-id", required=True)
    run.add_argument("--role", choices=("baseline", "post_fix"), default="baseline")
    run.add_argument("--baseline-result", type=Path, help="published baseline result.json; required for post_fix")
    run.add_argument("--scenarios", nargs="+", choices=tuple(ASSERTION_COUNTS))
    run.add_argument("--watchdog-seconds", type=float, default=30)
    args = parser.parse_args(argv)
    if args.command == "run":
        if (args.role == "post_fix") != (args.baseline_result is not None):
            parser.error("post_fix requires --baseline-result; baseline forbids it")
        repository = Path(__file__).resolve().parents[1]
        if str(repository) not in sys.path:
            sys.path.insert(0, str(repository))
        from scripts.week7_isolation import IsolationPolicy, PolicyError, HardIsolationUnavailable
        from scripts.week7_runner import run_design, RunnerError
        from scripts.week7_scoring import ScoringError
        # Direct script execution defines a second EvaluationDesign class under
        # __main__. Runtime/scorer interfaces require the canonical module type.
        from scripts.evaluate_week7 import load_design as load_run_design
        try:
            policy = IsolationPolicy(args.isolation_profile, args.acknowledge_no_hard_sandbox)
            code, path = run_design(load_run_design(), repository=repository, policy=policy,
                results_dir=args.results_dir, run_id=args.run_id, selected=args.scenarios,
                role=args.role, baseline_path=args.baseline_result, timeout=args.watchdog_seconds)
        except (PolicyError, HardIsolationUnavailable) as error:
            print("ISOLATION REJECTED: " + str(error), file=sys.stderr)
            return 2
        except (RunnerError, ScoringError, ValidationError, OSError) as error:
            print("EVALUATION HARNESS ERROR: " + str(error), file=sys.stderr)
            return 3
        print(f"Results published: {path} (exit {code}; inspect assertions and measurement coverage)")
        return code
    if args.command == "preflight":
        # Lazy import keeps validate and module import independent of isolation.
        if __package__:
            from scripts.week7_isolation import preflight as isolation_preflight, IsolationPolicy, PolicyError
        else:
            from week7_isolation import preflight as isolation_preflight, IsolationPolicy, PolicyError
        try:
            policy = IsolationPolicy(args.isolation_profile, args.acknowledge_no_hard_sandbox)
            code, report = isolation_preflight(Path(__file__).resolve().parents[1], args.python_only, policy=policy)
        except PolicyError as error:
            print("ISOLATION REJECTED: " + str(error), file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2, ensure_ascii=True))
        return code
    try:
        design = load_design(args.documents_dir)
    except (ValidationError, RecursionError) as error:
        print(f"INVALID: {error}", file=sys.stderr)
        return 1
    print(f"VALID: {design.dataset['dataset_id']} v{design.dataset['version']}")
    print("36 unique scenarios; 6 per category; 208 assertions mapped to criteria.")
    print(f"{len(design.dataset['fixtures'])} fixtures resolved; 3 retrieval modes; 5 verdict categories.")
    print("Structural validation only. No scenarios executed; no services initialized.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
