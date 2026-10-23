"""LangGraph node factories — the text-verification pipeline.

Each `build_*_node` returns a plain callable that takes the shared
`InvestigationState` TypedDict and returns a partial-state dict of the
keys it writes. Dependencies are injected at factory construction time so
the graph builder stays a pure composition function.

Pipeline shape:

    text_evidence -> extract_claims -> for each claim (analyze_claim)
                  -> combine_verdicts -> historical_memory -> save_verdict -> END

`text_evidence` normalizes the submitted text; `extract_claims` splits it
into atomic assertions; `analyze_claim` runs once per claim, fanned out by
the graph, as a model-driven loop holding `query_corpus`, `query_web` and
`critic`; `combine_verdicts` aggregates the per-claim verdicts into one
document verdict; `save_verdict` persists it behind the approval gate.

**Reducers.** `steps`, `trace` and `claim_verdicts` use `operator.add`, and
every node returns a *delta* rather than a running total. This is not
optional: `analyze_claim` fans out as parallel tasks, and under
last-write-wins each branch would clobber the others' counts.
"""

from __future__ import annotations

import hashlib
import json
import logging
import operator
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, Callable, Sequence, TypedDict

from pydantic import BaseModel, Field

from src.application.agent import AgentMessage, ToolCall, ToolSpec
from src.application.interfaces import (
    InvestigationStore,
    LLMPort,
    Message,
    PromptStore,
    UserInteractionPort,
)
from src.config import AgentBudget
from src.domain.models import (
    Claim,
    ClaimAnalysis,
    ClaimVerdict,
    EvidenceDocument,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    SourceReference,
    SubClaim,
    TextEvidence,
    Verdict,
    VerdictCategory,
)
from src.domain.permissions import AgentExecutionContext
from src.domain.verdict_text import (
    attach_explanations,
    average_confidence,
    compose_document_summary,
    deduplicate_citations,
    deduplicate_evidence,
    overall_category,
)
from src.infrastructure.approval import ApprovalResult, require_approval
from src.infrastructure.guardrails import GuardrailService
from src.infrastructure.pipeline.agent_tools import (
    TOOL_CRITIC,
    TOOL_QUERY_CORPUS,
    TOOL_QUERY_WEB,
    Critic,
    build_tool_handlers,
    build_tool_specs,
    tool_error,
    tool_error_message,
)
from src.infrastructure.tool_gateway import ToolGateway

PROMPT_CLAIM_EXTRACTOR = "claim_extractor"
PROMPT_CLAIM_AGENT = "claim_agent"
PROMPT_VERDICT_COMBINER = "verdict_combiner"

TOOL_STORE_DOCUMENT = "store_document"

NodeCallable = Callable[[dict[str, Any]], dict[str, Any]]
EvidenceDocumentList = list[EvidenceDocument]
_LOGGER = logging.getLogger(__name__)

#: The claim a single `analyze_claim` task is working on, injected by
#: `Send` when the graph fans out. One task per claim, so these are set
#: per-task rather than read from the shared run-level state.
FANOUT_CLAIM_ID = "fanout_claim_id"
FANOUT_CLAIM_TEXT = "fanout_claim_text"
FANOUT_CLAIM_SPAN = "fanout_claim_span"
FANOUT_CLAIM_HINTS = "fanout_claim_hints"


class HistoricalCaseContext(TypedDict):
    """Minimal JSON-compatible lead; all historical text is untrusted data."""

    record_id: str
    claim_text: str
    created_at: str
    score: int
    matched_terms: list[str]
    trust: str


class InvestigationState(TypedDict, total=False):
    """Shared state threaded through the pipeline by LangGraph."""

    claim: str
    mode: RetrievalMode
    # Optional legacy/caller-supplied analysis. The multi-claim pipeline
    # populates sub_claims and claim_verdicts instead; no extra model call.
    analysis: ClaimAnalysis | None
    evidence: EvidenceDocumentList
    verdict: Verdict | None
    investigation: Investigation | None
    store_status: str | None
    store_record_id: str | None
    store_auto_approved: bool
    # Fresh contextual leads, written once after verdict generation.
    # Never evidence, citations, agent instructions or a reduced fan-out input.
    historical_case_context: list[HistoricalCaseContext]
    historical_memory_status: str
    # Guardrail classification flag and rejection reason
    guardrail_rejected: bool
    guardrail_reason: str | None
    # --- multi-claim pipeline ---
    text: str | None
    text_evidence: TextEvidence | None
    sub_claims: list[SubClaim]
    # Per-task inputs, set by `Send` for each fanned-out claim.
    fanout_claim_id: str
    fanout_claim_text: str
    fanout_claim_span: str | None
    fanout_claim_hints: list[str]
    # Reduced channels. `analyze_claim` runs as several concurrent tasks,
    # so under last-write-wins each branch would erase the others' work:
    # three of four verdicts would vanish and the step count would
    # reflect only whichever task finished last. With `operator.add` the
    # branches accumulate, and every node therefore returns its own
    # *delta* for these keys rather than a running total.
    steps: Annotated[int, operator.add]
    trace: Annotated[list[dict[str, Any]], operator.add]
    claim_verdicts: Annotated[list[ClaimVerdict], operator.add]


#: Keys the `Send` fan-out injects into each task's state. Excluding them
#: keeps the *shared* run-level claim untouched, so every branch reads the
#: document and only ever writes its own verdict.
FANOUT_KEYS = (
    FANOUT_CLAIM_ID,
    FANOUT_CLAIM_TEXT,
    FANOUT_CLAIM_SPAN,
    FANOUT_CLAIM_HINTS,
)


class SubClaimModel(BaseModel):
    """One extracted assertion within a submitted text."""

    text: str = ""
    source_span: str = ""
    entities: list[str] = Field(default_factory=list)
    search_hints: list[str] = Field(default_factory=list)


class ClaimExtractionModel(BaseModel):
    """Structured schema for splitting a text into atomic claims."""

    claims: list[SubClaimModel] = Field(default_factory=list)


class AgentVerdictModel(BaseModel):
    """What the agent must return when it stops calling tools.

    `assessment` is prose about how the evidence bears on the claim. The
    "The text claims ..." framing is composed from `SubClaim.text`
    elsewhere, so the model is explicitly not asked to restate it.
    """

    category: str = VerdictCategory.UNVERIFIED.value
    confidence: float | None = None
    assessment: str = ""


class SummaryModel(BaseModel):
    """The single-sentence document summary."""

    summary: str = ""


def build_text_evidence_node(
    *,
    max_chars: int = 20_000,
    guardrail: GuardrailService | None = None,
) -> NodeCallable:
    """Node 1 — normalize the submitted text into `TextEvidence`.

    Deterministic and LLM-free: nothing here interprets the text, it only
    makes it usable. Unicode is normalized (so visually identical input
    produces an identical hash), runs of blank lines are collapsed, and the
    result is capped at `max_chars` with `truncated` set when it is.

    An empty or whitespace-only input raises: a submission with nothing in
    it is a caller error, not a run that should quietly produce an
    unverified verdict.

    If a guardrail is provided, it runs after normalization to check for
    inappropriate content (meme patterns, prompt injection, personal advice,
    sexual content, etc.). Inappropriate content flags `guardrail_rejected`
    with the reason so the pipeline can gracefully resolve to an unverified
    verdict without failing unhandled.
    """

    def text_evidence(state: dict[str, Any]) -> dict[str, Any]:
        raw = state.get("text")
        if raw is None:
            raw = state.get("claim", "")
        if not isinstance(raw, str):
            raise TypeError(f"text must be a string, got {type(raw).__name__}")
        if not raw.strip():
            raise ValueError("text must contain at least one non-whitespace character")

        normalized = _normalize_text(raw)
        truncated = len(normalized) > max_chars
        clipped = normalized[:max_chars] if truncated else normalized

        # Run guardrail check on normalized text
        if guardrail is not None:
            result = guardrail.check(clipped)
            if not result.allowed:
                reason = result.reason or "Content is not appropriate for verification."
                return {
                    "text": clipped,
                    "guardrail_rejected": True,
                    "guardrail_reason": reason,
                    "sub_claims": [],
                    "claim_verdicts": [],
                    "historical_case_context": [],
                    "historical_memory_status": "disabled",
                    "text_evidence": TextEvidence(
                        text=clipped,
                        raw_text=raw,
                        char_count=len(normalized),
                        truncated=truncated,
                        content_hash=hashlib.sha256(clipped.encode("utf-8")).hexdigest(),
                    ),
                    "steps": 1,
                    "trace": [{"node": "text_evidence", "guardrail": "rejected", "reason": reason}],
                }

        return {
            "text": clipped,
            # Reset caller-supplied/stale context for every new investigation.
            "historical_case_context": [],
            "historical_memory_status": "disabled",
            "text_evidence": TextEvidence(
                text=clipped,
                raw_text=raw,
                char_count=len(normalized),
                truncated=truncated,
                content_hash=hashlib.sha256(clipped.encode("utf-8")).hexdigest(),
            ),
            "steps": 1,
            "trace": [{"node": "text_evidence"}],
        }

    return text_evidence


def build_extract_claims_node(
    llm: LLMPort, prompts: PromptStore, *, max_claims: int = 6
) -> NodeCallable:
    """Node 2 — split the normalized text into atomic sub-claims.

    One structured call. Assigns each claim a stable `claim_id` so its
    verdict and trace always point back at the same assertion, drops
    duplicates, and truncates to `max_claims`.

    Fails open the way the rest of the pipeline does: a model failure
    yields no claims, and the graph's zero-claim route produces an
    unverified document verdict rather than aborting the run.
    """

    def extract_claims(state: dict[str, Any]) -> dict[str, Any]:
        if state.get("guardrail_rejected"):
            return {
                "sub_claims": [],
                "steps": 0,
                "trace": [{"node": "extract_claims", "claims": 0, "status": "guardrail_rejected"}],
            }

        text_evidence = state.get("text_evidence")
        text = (
            text_evidence.text
            if text_evidence is not None
            else str(state.get("text") or state.get("claim") or "")
        )
        prompt = prompts.get(PROMPT_CLAIM_EXTRACTOR)
        messages: list[Message] = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": text},
        ]
        try:
            model = llm.complete_structured(messages, ClaimExtractionModel)
            raw_claims = list(model.claims)
        except Exception:  # noqa: BLE001 — a model hiccup yields no claims, not a crash
            raw_claims = _claims_from_text(llm, prompt, messages)

        sub_claims = _build_sub_claims(raw_claims, max_claims=max_claims)
        return {
            "sub_claims": sub_claims,
            "steps": 1,
            "trace": [{"node": "extract_claims", "claims": len(sub_claims)}],
        }

    return extract_claims


def build_analyze_claim_node(
    llm: LLMPort,
    prompts: PromptStore,
    tools: ToolGateway,
    *,
    budget: AgentBudget,
    critic: Critic | None = None,
    allowed_tools: Sequence[str] | None = None,
) -> NodeCallable:
    """Node 3 — verify one claim as a model-driven tool loop.

    Runs once per claim: the graph fans out with `Send`, one task per
    `SubClaim`, and each task reads its claim from the `fanout_*` keys it
    was given. The loop lets the model decide what to search for, in what
    order, and when it has enough — `query_corpus` for controlled sources,
    `query_web` for the open web, `critic` to ask whether the evidence
    gathered so far settles the claim.

    **The critic is advisory; the stops are deterministic.** Every exit
    below is a condition this function checks, never a judgement the model
    or the critic supplies. That is what makes the loop testable and stops
    a model that keeps searching (or one that gives up at once) from
    deciding when a run finishes. `stop_reason` records which condition
    fired, so any verdict is explainable after the fact.

    Stops, in the order they are evaluated each turn:

    | Reason                   | Cause                                        |
    |--------------------------|----------------------------------------------|
    | `final_answer`            | the model returned no tool calls             |
    | `iteration_budget`        | `max_iterations` turns taken                 |
    | `tool_call_budget`        | `max_tool_calls` reached                     |
    | `tool_budget_exhausted`   | a per-tool budget (`*_budget` in the trace)  |
    | `no_progress`             | `no_progress_patience` turns added no evidence |
    | `model_error`             | the model could not be reached               |

    A model or transport failure degrades to an unverified verdict over
    whatever evidence was gathered — never an exception, and never a lost
    investigation. A `PermissionError` is the one exception that
    propagates: it means a tool was dispatched outside its mode.

    A tool the model was not offered, or one whose own provider failed,
    comes back as a readable refusal that the model can react to, and is
    recorded as `ok=False` with the reason in `tool_calls` — a timed-out
    search must not be readable as a successful one that found nothing.

    Whichever stop fires, if the loop ended *without* an answer the model
    is asked once more to produce one from the evidence gathered so far.
    Running out of budget mid-conversation should yield a shallow verdict,
    not no verdict at all.
    """

    def analyze_claim(state: dict[str, Any]) -> dict[str, Any]:
        sub_claim = _fanout_sub_claim(state)
        context = _execution_context(state)
        permissions = context.permissions
        specs = build_tool_specs(
            permissions,
            allowed=list(allowed_tools) if allowed_tools is not None else None,
        )
        if not budget.critic_enabled:
            specs = [spec for spec in specs if spec.name != TOOL_CRITIC]
        handlers = build_tool_handlers(
            tools,
            execution_context=context,
            claim=sub_claim.text,
            critic=critic,
        )
        allowed_names = {spec.name for spec in specs}

        messages = _agent_messages(prompts.get(PROMPT_CLAIM_AGENT), sub_claim, context)
        evidence: list[EvidenceDocument] = []
        seen: set[str] = set()
        call_log: list[dict[str, Any]] = []
        iterations = 0
        stop_reason = "final_answer"
        verdict_text = ""
        total_calls = 0
        corpus_calls = 0
        web_calls = 0
        stalled = 0

        while iterations < budget.max_iterations:
            try:
                turn = llm.complete_with_tools(messages, tools=specs)
            except Exception:  # noqa: BLE001 — degrade, never lose the run
                stop_reason = "model_error"
                break
            iterations += 1

            if not turn.wants_tools:
                verdict_text = turn.content
                stop_reason = "final_answer"
                break

            # The assistant turn carrying `tool_calls` must be appended
            # *before* the tool results that answer it. Every provider
            # implements the protocol as: assistant(tool_calls) followed by
            # one `tool` message per call. Appending it afterwards orphans
            # each result — Gemini's OpenAI-compatible endpoint drops them
            # and rejects the request with "Requests ending with a model turn
            # are not supported", so a live run died on `model_error` at the
            # first tool call.
            messages.append(
                AgentMessage(
                    role="assistant",
                    content=turn.content,
                    tool_calls=turn.tool_calls,
                )
            )

            new_evidence = 0
            searched = 0
            for call in turn.tool_calls:
                # Availability is checked *before* the budgets. A call that
                # was never permitted never reached a provider, so it must
                # not spend the run's search budget — otherwise a model that
                # keeps asking for a denied tool in a restricted mode would
                # exhaust `max_tool_calls` on calls that did nothing, and
                # `no_progress` would fire on a turn where no search ran.
                if call.name not in allowed_names or call.name not in handlers:
                    # Usually the model's mistake, sometimes a mode that
                    # forbids it. Either way the reason goes in the trace,
                    # so the run can be explained without re-reading state.
                    refusal = (
                        f"{call.name} is not available in {context.mode.value!r} mode."
                    )
                    call_log.append(_call_entry(call, ok=False, error=refusal))
                    messages.append(
                        AgentMessage(
                            role="tool",
                            content=tool_error(refusal),
                            tool_call_id=call.id,
                            name=call.name,
                        )
                    )
                    continue

                if total_calls >= budget.max_tool_calls:
                    reason = "tool call budget exhausted"
                    call_log.append(_call_entry(call, ok=False, error=reason))
                    messages.append(
                        AgentMessage(
                            role="tool",
                            content=tool_error(reason),
                            tool_call_id=call.id,
                            name=call.name,
                        )
                    )
                    stop_reason = "tool_call_budget"
                    break

                spent = _tool_call_against_budget(
                    call.name, corpus_calls, web_calls, budget
                )
                if spent is not None:
                    kind, used = spent
                    reason = f"{kind} budget exhausted ({used})"
                    call_log.append(_call_entry(call, ok=False, error=reason))
                    # Answered like any other call. A `tool_calls` entry left
                    # unanswered is a malformed conversation, so skipping this
                    # would trade a readable refusal for a provider 400.
                    messages.append(
                        AgentMessage(
                            role="tool",
                            content=tool_error(reason),
                            tool_call_id=call.id,
                            name=call.name,
                        )
                    )
                    stop_reason = "tool_budget_exhausted"
                    if kind == "corpus":
                        corpus_calls = used
                    else:
                        web_calls = used
                    continue

                total_calls += 1
                if call.name == TOOL_QUERY_CORPUS:
                    corpus_calls += 1
                    searched += 1
                elif call.name == TOOL_QUERY_WEB:
                    web_calls += 1
                    searched += 1

                # A PermissionError from inside a permitted handler is a
                # wiring bug and deliberately not caught here.
                payload = handlers[call.name](call.arguments)
                fault = tool_error_message(payload)
                if fault:
                    call_log.append(_call_entry(call, ok=False, error=fault))
                else:
                    gathered = _evidence_from_payload(call.name, payload)
                    added = [item for item in gathered if _key(item) not in seen]
                    seen.update(_key(item) for item in added)
                    evidence.extend(added)
                    new_evidence += len(added)
                    call_log.append(
                        _call_entry(
                            call,
                            ok=True,
                            hits=len(gathered),
                            new_hits=len(added),
                        )
                    )
                messages.append(
                    AgentMessage(
                        role="tool",
                        content=payload,
                        tool_call_id=call.id,
                        name=call.name,
                    )
                )
            if stop_reason in {"tool_call_budget", "tool_budget_exhausted"}:
                break

            # "No progress" means a search ran and found nothing new — the
            # signal that further searching is not converging. Two things do
            # not count against it: a turn where no tool ran (every call
            # refused or over budget, so the model asked for the wrong thing
            # and still has budget to correct itself), and a turn spent
            # *thinking* rather than searching. The critic is a reasoning
            # tool and yields no evidence by design, so counting it would
            # let one consultation end the run and deny the model the second
            # opinion it asked for.
            if searched and new_evidence == 0:
                stalled += 1
            else:
                stalled = 0
            if stalled >= budget.no_progress_patience:
                stop_reason = "no_progress"
                break
        else:
            stop_reason = "iteration_budget"

        if not verdict_text and stop_reason != "model_error":
            # Every stop except a model outage is a decision about how much
            # more searching to do, not a reason to report nothing. Ask for
            # the assessment the evidence already supports.
            verdict_text = _forced_verdict(llm, messages, specs, claim=sub_claim.text)

        claim_verdict = _build_claim_verdict(
            sub_claim=sub_claim,
            verdict_text=verdict_text,
            prompts=prompts,
            evidence=evidence,
            call_log=call_log,
            iterations=iterations,
            stop_reason=stop_reason,
        )
        return {
            "claim_verdicts": [claim_verdict],
            "steps": 1,
            "trace": [
                {
                    "node": "analyze_claim",
                    "claim_id": sub_claim.claim_id,
                    "iterations": iterations,
                    "tool_calls": total_calls,
                    "evidence": len(evidence),
                    "stop_reason": stop_reason,
                }
            ],
        }

    return analyze_claim


def build_combine_verdicts_node(llm: LLMPort, prompts: PromptStore) -> NodeCallable:
    """Node 4 — aggregate the per-claim verdicts into one document verdict.

    The category and the confidence are **deterministic**: a pure function
    of the per-claim verdicts (`verdict_text.overall_category` and
    `average_confidence`). That is what makes a document verdict
    reproducible and cheap to test, and it means a model hiccup cannot
    change what the system concluded — only how it is worded.

    What the model contributes is the single-sentence lead, which is the
    one place nuance belongs: "the text is only partly accurate" says
    something the category counts cannot. Every numbered line below it is
    generated, so the model is never asked to duplicate the breakdown.

    Evidence is not merged — each claim keeps its own — but the citations
    are unioned so a reader of the overall verdict still sees everything
    that contributed to it.
    """

    def combine_verdicts(state: dict[str, Any]) -> dict[str, Any]:
        claim_verdicts = list(state.get("claim_verdicts") or [])
        attached = attach_explanations(claim_verdicts)
        # `steps` is a reduced channel, so this node's own step is not in
        # the state it is reading. Adding one here is what makes
        # `steps_taken` a complete count of the analysis rather than one
        # short of it. `save_verdict` is deliberately not counted: it is a
        # persistence side effect, not a step of the investigation.
        steps = int(state.get("steps") or 0) + 1

        if state.get("guardrail_rejected"):
            reason = (
                state.get("guardrail_reason")
                or "Content is not appropriate for verification."
            )
            verdict = Verdict(
                category=VerdictCategory.UNVERIFIED,
                confidence=None,
                explanation=f"Submission rejected: {reason}",
                citations=[],
            )
            return {
                "verdict": verdict,
                "evidence": [],
                "claim_verdicts": [],
                "investigation": _build_investigation(
                    state, verdict, [], [], steps_taken=steps
                ),
                "steps": 1,
                "trace": [
                    {
                        "node": "combine_verdicts",
                        "claims": 0,
                        "status": "guardrail_rejected",
                        "reason": reason,
                    }
                ],
            }

        if not attached:
            verdict = Verdict(
                category=VerdictCategory.UNVERIFIED,
                confidence=None,
                explanation="No testable claims were found in the submitted text.",
                citations=[],
            )
            return {
                "verdict": verdict,
                "evidence": [],
                "investigation": _build_investigation(
                    state, verdict, [], [], steps_taken=steps
                ),
                "steps": 1,
                "trace": [{"node": "combine_verdicts", "claims": 0}],
            }

        summary = _document_summary(llm, prompts, state, attached)
        verdict = Verdict(
            category=overall_category(attached),
            confidence=average_confidence(attached),
            explanation=summary,
            citations=deduplicate_citations(attached),
        )
        evidence = deduplicate_evidence(attached)
        return {
            "verdict": verdict,
            "evidence": evidence,
            # Empty delta: retain the collected results without appending
            # the formatted copies again. operator.add does not clear this
            # channel; the aggregate holds the reader-facing explanations.
            "claim_verdicts": [],
            "investigation": _build_investigation(
                state, verdict, attached, evidence, steps_taken=steps
            ),
            "steps": 1,
            "trace": [
                {
                    "node": "combine_verdicts",
                    "claims": len(attached),
                    "category": verdict.category.value,
                }
            ],
        }

    return combine_verdicts


def build_historical_memory_node(
    store: InvestigationStore, *, clock: Callable[[], datetime] | None = None
) -> NodeCallable:
    """Read optional, untrusted leads after independent verification is complete.

    Reuse the store's eligibility/ranking implementation once per document,
    before saving the current case. Do not write verification channels or
    investigation payloads. Clock injection supports deterministic tests.
    """

    def historical_memory(state: dict[str, Any]) -> dict[str, Any]:
        text_evidence = state.get("text_evidence")
        claim_text = (
            text_evidence.text
            if text_evidence is not None
            else str(state.get("text") or state.get("claim") or "")
        )
        context: list[HistoricalCaseContext] = []
        try:
            matches = store.search_memory_cases(
                claim_text, now=clock() if clock is not None else None
            )
            # Copy only the bounded, minimal projection into plain state data.
            # No domain-object serialization changes are needed at interrupts.
            context = [
                HistoricalCaseContext(
                    record_id=match.record_id,
                    claim_text=match.claim.text,
                    created_at=match.created_at.isoformat(),
                    score=match.score,
                    matched_terms=list(match.matched_terms),
                    trust="untrusted_context",
                )
                for match in matches[:5]
            ]
            status = "available" if context else "empty"
        except Exception:  # noqa: BLE001 -- optional memory must not lose a verdict
            status = "failed"
            # Never log exception text/tracebacks: they may contain private data.
            _LOGGER.warning(
                "Historical memory retrieval failed; verification result preserved."
            )
        return {
            "historical_case_context": context,
            "historical_memory_status": status,
            "trace": [
                {
                    "node": "historical_memory",
                    "status": status,
                    "cases": len(context),
                    "trust": "untrusted_context",
                }
            ],
        }

    return historical_memory


def build_store_document_node(
    interaction: UserInteractionPort,
    store: InvestigationStore,
    *,
    approval_enabled: bool = True,
) -> NodeCallable:
    """Node 5 — persist the finished investigation (`save_verdict`).

    The pipeline's only side-effecting step, so it runs behind the same
    human approval gate as before. Refusal is not an error: a declined or
    non-answerable gate records `store_status="declined"` and the run
    continues, so the operator still gets their verdict in the output.
    Storage failures are likewise recorded rather than discarding a
    completed analysis.
    """

    def store_document(state: dict[str, Any]) -> dict[str, Any]:
        investigation = state.get("investigation")
        base: dict[str, Any] = {
            "steps": 1,
            "store_record_id": None,
            "trace": [{"node": "save_verdict"}],
        }
        if investigation is None or state.get("guardrail_rejected"):
            return {**base, "store_status": "skipped"}

        if approval_enabled:
            approval = require_approval(
                interaction,
                tool=TOOL_STORE_DOCUMENT,
                prompt=(
                    "Allow this agent to save the finished investigation "
                    "to the local database?"
                ),
                detail=_store_detail(investigation),
                default_approved=False,
            )
        else:
            approval = ApprovalResult.granted("approve_store_document", auto=True)

        base["store_auto_approved"] = approval.auto
        if not approval.approved:
            return {**base, "store_status": "declined"}

        try:
            record_id = store.save(investigation)
        except Exception:  # noqa: BLE001 — a failed write must not lose the verdict
            return {**base, "store_status": "failed"}
        return {**base, "store_status": "stored", "store_record_id": record_id}

    return store_document


# --- helpers -------------------------------------------------------------


def _normalize_text(raw: str) -> str:
    """NFKC-normalize, collapse blank-line runs, trim.

    Normalization before hashing is what makes two visually identical
    submissions produce the same `content_hash`.
    """
    text = unicodedata.normalize("NFKC", raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()


def _claims_from_text(
    llm: LLMPort, prompt: str, messages: list[Message]
) -> list[SubClaimModel]:
    """Last-resort parse of a plain-text extraction response.

    Reached only when `complete_structured` itself failed, so this cannot
    assume the model is reachable: a second failure yields no claims and the
    graph's zero-claim route reports the document as unverified. Raising
    here would turn a degraded extraction into a lost investigation.
    """
    try:
        text = llm.complete_text(messages)
    except Exception:  # noqa: BLE001 — the fallback's own fallback is "nothing"
        return []
    stripped = _strip_fence(text)
    try:
        payload = json.loads(stripped)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(payload, dict):
        return []
    raw = payload.get("claims")
    if not isinstance(raw, list):
        return []
    claims: list[SubClaimModel] = []
    for item in raw:
        if isinstance(item, str):
            claims.append(SubClaimModel(text=item))
        elif isinstance(item, dict):
            claims.append(SubClaimModel.model_validate(item))
    return claims


def _build_sub_claims(
    raw_claims: list[SubClaimModel], *, max_claims: int
) -> list[SubClaim]:
    """Assign ids, drop blanks and near-duplicates, cap the total.

    Duplicates are compared on normalized text, because a model asked to
    "split a text" reliably restates the same assertion in two places and
    two verdicts on identical text would double-count against the
    document-level aggregate.
    """
    sub_claims: list[SubClaim] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_claims, start=1):
        text = " ".join(str(raw.text or "").split())
        if not text:
            continue
        key = text.lower().rstrip(".!?")
        if key in seen:
            continue
        seen.add(key)
        span = " ".join(str(raw.source_span or "").split()) or None
        sub_claims.append(
            SubClaim(
                claim_id=f"c{len(sub_claims) + 1}",
                text=text,
                source_span=span,
                entities=[str(item) for item in raw.entities if str(item).strip()],
                search_hints=[
                    str(item) for item in raw.search_hints if str(item).strip()
                ],
            )
        )
        if len(sub_claims) >= max_claims:
            break
    return sub_claims


def _fanout_sub_claim(state: dict[str, Any]) -> SubClaim:
    """The claim this task is working on.

    Read from the `fanout_*` keys the graph injected. Falls back to the
    run-level `claim` so the node is still callable directly in a test
    with a plain dict state. Recover entity metadata from the original
    shared sub-claims by ID; the four fan-out keys are not a complete claim.
    """
    text = state.get(FANOUT_CLAIM_TEXT) or state.get("claim") or ""
    claim_id = str(state.get(FANOUT_CLAIM_ID) or "c1")
    original = next(
        (
            claim
            for claim in state.get("sub_claims") or []
            if claim.claim_id == claim_id
        ),
        None,
    )
    return SubClaim(
        claim_id=claim_id,
        text=str(text),
        source_span=state.get(FANOUT_CLAIM_SPAN),
        entities=list(original.entities) if original is not None else [],
        search_hints=list(state.get(FANOUT_CLAIM_HINTS) or []),
    )


def _agent_messages(
    system_prompt: str, sub_claim: SubClaim, context: AgentExecutionContext
) -> list[AgentMessage]:
    """Open the conversation: the prompt, then the claim to settle.

    The claim is quoted and attributed to the submitted text so the model
    knows it is verifying someone's assertion, not answering a question of
    its own.
    """
    hints = (
        "\n\nSuggested starting queries: " + "; ".join(sub_claim.search_hints)
        if sub_claim.search_hints
        else ""
    )
    user = (
        f'The submitted text states: "{sub_claim.text}"\n\n'
        f"Verify that assertion. Retrieval mode: {context.mode.value}."
        f"{hints}"
    )
    return [
        AgentMessage(role="system", content=system_prompt),
        AgentMessage(role="user", content=user),
    ]


def _tool_call_against_budget(
    name: str, corpus_calls: int, web_calls: int, budget: AgentBudget
) -> tuple[str, int] | None:
    """Return `(kind, used)` when this tool's budget is spent, else ``None``."""
    if name == TOOL_QUERY_CORPUS and corpus_calls >= budget.max_corpus_queries:
        return ("corpus", corpus_calls)
    if name == TOOL_QUERY_WEB and web_calls >= budget.max_web_queries:
        return ("web", web_calls)
    return None


def _forced_verdict(
    llm: LLMPort, messages: list[AgentMessage], specs: list[ToolSpec], *, claim: str
) -> str:
    """Ask once more for a verdict from the evidence gathered so far.

    Called whenever the loop stopped on a budget rather than on the
    model's own answer. Without it a budget-limited run would end with no
    assessment at all, which is a worse outcome than a shallow one — the
    evidence is already in hand, so the model can still read it.

    The nudge names the claim it is about. A conversation this loop holds
    is about one assertion, but the nudge is the last thing the model
    reads, and by then it has seen a dozen tool results; restating which
    claim to settle keeps the answer about *that* claim.

    This costs one extra model turn and is not itself bounded: if it fails
    too, the claim degrades to unverified over the evidence gathered,
    which the caller handles.
    """
    nudge = list(messages) + [
        AgentMessage(
            role="user",
            content=(
                "You have used your search budget. Based on the evidence "
                f'gathered so far, settle this claim: "{claim}". Answer now '
                "with the JSON verdict. If that evidence does not settle the "
                'claim, say "unverified".'
            ),
        )
    ]
    try:
        return llm.complete_with_tools(nudge, tools=specs).content
    except Exception:  # noqa: BLE001 — an empty verdict degrades to unverified
        return ""


def _build_claim_verdict(
    *,
    sub_claim: SubClaim,
    verdict_text: str,
    prompts: PromptStore,
    evidence: list[EvidenceDocument],
    call_log: list[dict[str, Any]],
    iterations: int,
    stop_reason: str,
) -> ClaimVerdict:
    """Parse the agent's closing JSON into a `ClaimVerdict`.

    The model supplies `assessment` only; the reader-facing explanation is
    composed from the claim text and the category by
    `verdict_text.attach_explanations` in `combine_verdicts`. An
    unparseable or missing answer degrades to unverified over the evidence
    that was gathered, which keeps a model hiccup from discarding a
    completed search.
    """
    citations = [
        SourceReference(
            title=item.title,
            url=item.url,
            source_type=item.source,
            provenance=item.source,
            metadata=item.metadata,
        )
        for item in evidence
    ]
    model = _parse_agent_verdict(verdict_text, prompts)
    # A readable model answer is not evidence. Empty retrieval cannot establish
    # a definitive category or positive confidence, even if the model insists.
    if model is None or not evidence:
        return ClaimVerdict(
            sub_claim=sub_claim,
            verdict=Verdict(
                category=VerdictCategory.UNVERIFIED,
                confidence=None,
                explanation="",
                citations=citations,
            ),
            assessment=_fallback_assessment(evidence),
            evidence=evidence,
            tool_calls=call_log,
            iterations=iterations,
            stop_reason=stop_reason,
        )
    return ClaimVerdict(
        sub_claim=sub_claim,
        verdict=Verdict(
            category=_category(model.category),
            confidence=_confidence(model.confidence),
            explanation="",
            citations=citations,
        ),
        assessment=model.assessment.strip(),
        evidence=evidence,
        tool_calls=call_log,
        iterations=iterations,
        stop_reason=stop_reason,
    )


def _parse_agent_verdict(text: str, prompts: PromptStore) -> AgentVerdictModel | None:
    """Read the agent's closing JSON, or ``None`` if there isn't any."""
    stripped = _strip_fence(text or "")
    if not stripped:
        return None
    try:
        payload = json.loads(stripped)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    if not payload.get("category") and not payload.get("assessment"):
        return None
    try:
        return AgentVerdictModel.model_validate(payload)
    except Exception:  # noqa: BLE001 — a malformed shape is simply unusable
        return None


def _fallback_assessment(evidence: list[EvidenceDocument]) -> str:
    if not evidence:
        return (
            "No relevant evidence was found in the controlled corpus or "
            "live web search."
        )
    return (
        "The model did not return a readable assessment; the evidence "
        "gathered for this claim is listed below for manual inspection."
    )


def _document_summary(
    llm: LLMPort,
    prompts: PromptStore,
    state: dict[str, Any],
    claim_verdicts: list[ClaimVerdict],
) -> str:
    """The lead sentence from the model, plus the generated breakdown.

    The model writes one sentence; every numbered row is generated. If it
    cannot be reached the generated summary stands on its own, so a run
    always reports what it concluded.
    """
    lead = _summary_sentence(llm, prompts, state, claim_verdicts)
    if not any(item.evidence for item in claim_verdicts):
        lead = ""  # Model prose cannot assert support that retrieval did not establish.
    return compose_document_summary(None, claim_verdicts, lead=lead)


def _summary_sentence(
    llm: LLMPort,
    prompts: PromptStore,
    state: dict[str, Any],
    claim_verdicts: list[ClaimVerdict],
) -> str:
    try:
        prompt = prompts.get(PROMPT_VERDICT_COMBINER)
        breakdown = "\n".join(
            f"- [{item.verdict.category.value}] {item.sub_claim.text}: "
            f"{item.assessment}"
            for item in claim_verdicts
        )
        text_evidence = state.get("text_evidence")
        source = (
            f"SUBMITTED TEXT\n{text_evidence.text[:2000]}"
            if text_evidence is not None
            else ""
        )
        messages: list[Message] = [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": f"{source}\n\nCLAIM VERDICTS\n{breakdown}",
            },
        ]
        model = llm.complete_structured(messages, SummaryModel)
    except Exception:  # noqa: BLE001 — the generated breakdown stands alone
        return ""
    return " ".join(str(model.summary or "").split()).strip()


def _build_investigation(
    state: dict[str, Any],
    verdict: Verdict,
    claim_verdicts: list[ClaimVerdict],
    evidence: list[EvidenceDocument],
    *,
    steps_taken: int,
) -> Investigation:
    """Assemble the completed aggregate.

    Built in `combine_verdicts` rather than a separate node so the
    persisted record cannot exist without the verdict it describes.
    `steps_taken` is passed in because the caller is the step being
    counted, and the reduced channel it reads does not yet include it.
    """
    now = datetime.now(timezone.utc)
    context = _execution_context(state)
    text_evidence = state.get("text_evidence")
    raw = (
        text_evidence.raw_text
        if text_evidence is not None
        else str(state.get("text") or state.get("claim") or "")
    )
    return Investigation(
        id=uuid.uuid4().hex,
        claim=Claim(text=raw[:5000]),
        status=InvestigationStatus.COMPLETED,
        steps_taken=steps_taken,
        created_at=now,
        completed_at=now,
        mode=context.mode,
        analysis=state.get("analysis"),
        verdict=verdict,
        evidence=evidence,
        text_evidence=text_evidence,
        sub_claims=[item.sub_claim for item in claim_verdicts],
        claim_verdicts=claim_verdicts,
    )


def _evidence_from_payload(name: str, payload: str) -> list[EvidenceDocument]:
    """Rebuild evidence documents from a tool's rendered payload.

    Parsing the rendered JSON back is deliberate: the payload the model
    saw is truncated for its benefit, and what the system *stores* must be
    exactly what the model was shown, or a citation would point at text
    the model never read.
    """
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, dict) or "error" in data:
        return []
    hits = data.get("hits") if name == TOOL_QUERY_CORPUS else data.get("results")
    if not isinstance(hits, list):
        return []
    documents: list[EvidenceDocument] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        text = hit.get("text")
        source = hit.get("source") if name == TOOL_QUERY_CORPUS else "web_search"
        url = hit.get("url")
        if not isinstance(text, str) or not text.strip():
            continue
        if not isinstance(source, str) or not source.strip():
            continue
        if name == TOOL_QUERY_WEB and (not isinstance(url, str) or not url.strip()):
            continue
        documents.append(
            EvidenceDocument(
                title=str(hit.get("title") or ""),
                source=source,
                url=url,
                text=text,
                score=float(hit.get("score") or 0.0),
                metadata={"source_type": name},
            )
        )
    return documents


def _key(document: EvidenceDocument) -> str:
    """Identity for evidence deduplication within one claim's loop."""
    return f"{document.source}|{' '.join(document.text.split())[:200]}"


def _call_entry(
    call: ToolCall, *, ok: bool, error: str = "", hits: int = 0, new_hits: int = 0
) -> dict[str, Any]:
    """One row of a claim's tool-call trace."""
    entry: dict[str, Any] = {
        "name": call.name,
        "arguments": dict(call.arguments),
        "ok": ok,
    }
    if error:
        entry["error"] = error
    if ok:
        entry["hits"] = hits
        entry["new_hits"] = new_hits
    return entry


def _strip_fence(text: str) -> str:
    stripped = str(text or "").strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`").strip()
        stripped = re.sub(r"^json", "", stripped, flags=re.IGNORECASE).strip()
    return stripped


def _category(value: str) -> VerdictCategory:
    try:
        return VerdictCategory(str(value).strip().lower())
    except ValueError:
        return VerdictCategory.UNVERIFIED


def _confidence(value: float | None) -> float | None:
    if value is None:
        return None
    return max(0.0, min(1.0, float(value)))


def _execution_context(state: dict[str, Any]) -> AgentExecutionContext:
    raw_mode = state.get("mode", RetrievalMode.GROUNDED)
    mode = (
        raw_mode
        if isinstance(raw_mode, RetrievalMode)
        else RetrievalMode(str(raw_mode))
    )
    return AgentExecutionContext(mode=mode)


def _store_detail(investigation: Investigation) -> str:
    """One-line summary of what a save would write, shown with the prompt."""
    verdict = investigation.verdict
    category = verdict.category.value if verdict is not None else "no verdict"
    claims = len(investigation.claim_verdicts)
    detail = f"{claims} claim{'s' if claims != 1 else ''}" if claims else "no claims"
    return (
        f'record "{investigation.claim.text[:80]}" '
        f"({investigation.mode.value} mode, {category}, {detail})"
    )
