"""The tool-calling agent: `query_corpus`, `query_web`, and `critic`.

`analyze_claim` is no longer a sequence of fixed retrieval nodes — it is
one model-driven loop that decides which tool to call next. That moves
two concerns out of the pipeline and into this module:

**What a tool looks like to the model.** `build_tool_specs` derives the
catalog from `ToolPermissions`, so a run in `corpus-only` mode is never
shown `query_web` and cannot ask for it. Tool availability is decided
here, at the edge of the loop, rather than by which graph nodes happen to
be registered.

**What a tool's result looks like.** `ToolGateway` returns rich domain
objects; a model needs compact, bounded JSON. The `*_result` functions
render payloads and, critically, are *total* — they never raise. A tool
that fails returns a readable error the model can react to, which is what
keeps a Tavily outage from aborting a whole investigation.

The critic is deliberately built here too. It is a tool the model calls
to ask "is this enough?", but unlike the retrieval tools it is backed by
the LLM rather than by a port, and it is not mode-restricted: judging
evidence is not retrieval.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, Field

from src.application.agent import ToolSpec
from src.application.interfaces import LLMPort, PromptStore
from src.domain.permissions import ToolPermissions
from src.infrastructure.tool_gateway import ToolGateway

#: Tool names. These are the identifiers the model sees and the ones the
#: dispatch table is keyed by, so they are constants rather than literals
#: scattered through the pipeline.
TOOL_QUERY_CORPUS = "query_corpus"
TOOL_QUERY_WEB = "query_web"
TOOL_CRITIC = "critic"

PROMPT_CRITIC = "critic"


# --- tool specifications -------------------------------------------------


_CORPUS_SPEC = ToolSpec(
    name=TOOL_QUERY_CORPUS,
    description=(
        "Search the controlled TruthLens corpus (Ugandan government "
        "legislation and fact-check documents) for chunks relevant to a "
        "query. Returns ranked excerpts with their source and score. "
        "Prefer this for legal, constitutional and official claims."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "A focused search query. Not the whole claim.",
            },
            "top_k": {
                "type": "integer",
                "description": "Maximum chunks to return (default 5).",
            },
        },
        "required": ["query"],
    },
)

_WEB_SPEC = ToolSpec(
    name=TOOL_QUERY_WEB,
    description=(
        "Search the open web for current information about a query. "
        "Returns a synthesised answer plus ranked page excerpts. Use this "
        "for facts outside the controlled corpus, such as a person's "
        "current age or office."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "A focused search query. Not the whole claim.",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum results to return (default 5).",
            },
        },
        "required": ["query"],
    },
)

_CRITIC_SPEC = ToolSpec(
    name=TOOL_CRITIC,
    description=(
        "Ask whether the evidence gathered so far is sufficient to settle "
        "a claim. Returns whether it is sufficient, what is still "
        "missing, and a suggested next query. Call this before concluding "
        "when the evidence is thin or contradictory."
    ),
    parameters={
        "type": "object",
        "properties": {
            "reasoning": {
                "type": "string",
                "description": "What the evidence gathered so far shows.",
            },
            "claim": {
                "type": "string",
                "description": "The claim being verified.",
            },
        },
        "required": ["reasoning", "claim"],
    },
)


def build_tool_specs(
    permissions: ToolPermissions,
    *,
    allowed: list[str] | None = None,
) -> list[ToolSpec]:
    """The tools a run may call, from its mode's permissions.

    `allowed` is an optional operator-level restriction from
    `Settings.allowed_tools`. It can only ever *narrow* the mode's
    permissions — a name absent from `allowed` is dropped, and a name in
    `allowed` that the mode denies is never added. The model therefore
    cannot widen its own access by asking for a different tool.
    """
    catalogue = (
        (TOOL_QUERY_CORPUS, permissions.corpus_search, _CORPUS_SPEC),
        (TOOL_QUERY_WEB, permissions.web_search, _WEB_SPEC),
        # The critic inspects evidence the model already has; it retrieves
        # nothing, so mode permissions do not restrict it.
        (TOOL_CRITIC, True, _CRITIC_SPEC),
    )
    allow_set = set(allowed) if allowed is not None else None
    return [
        spec
        for name, permitted, spec in catalogue
        if permitted and (allow_set is None or name in allow_set)
    ]


# --- the critic ----------------------------------------------------------


class CriticModel(BaseModel):
    """Structured schema for the critic's judgement (JSON mode)."""

    sufficient: bool = False
    gaps: list[str] = Field(default_factory=list)
    next_query_hint: str = ""
    confidence_in_evidence: float | None = None


@dataclass(frozen=True)
class CriticReport:
    """The critic's answer: is the gathered evidence enough to conclude?"""

    sufficient: bool
    gaps: list[str] = field(default_factory=list)
    next_query_hint: str = ""
    confidence_in_evidence: float | None = None

    def as_tool_result(self) -> dict[str, Any]:
        """Render the report as the payload the model reads back."""
        return {
            "sufficient": self.sufficient,
            "gaps": self.gaps,
            "next_query_hint": self.next_query_hint,
            "confidence_in_evidence": self.confidence_in_evidence,
        }


#: What the critic reports when it cannot be reached. Fails *open* on
#: sufficiency — an unavailable critic must not be read as "the evidence
#: is fine", or a model outage would silently end every investigation
#: early with a confident verdict.
CRITIC_UNAVAILABLE = CriticReport(
    sufficient=False,
    gaps=["The critic could not be reached, so sufficiency is unconfirmed."],
)


class Critic:
    """Judges whether the evidence gathered for a claim is sufficient.

    Advisory by design: the agent loop's stop conditions are deterministic
    and do not consult this. The critic shapes the model's behaviour
    (telling it what is still missing) without being able to terminate a
    run, so a model that never calls it still terminates correctly.
    """

    def __init__(self, llm: LLMPort, prompts: PromptStore) -> None:
        self._llm = llm
        self._prompts = prompts

    def review(self, claim: str, reasoning: str, evidence_summary: str) -> CriticReport:
        """Return the critic's judgement, or `CRITIC_UNAVAILABLE` on failure."""
        try:
            prompt = self._prompts.get(PROMPT_CRITIC)
            messages = [
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": (
                        f"CLAIM\n{claim}\n\n"
                        f"CANDIDATE REASONING\n{reasoning}\n\n"
                        f"EVIDENCE SO FAR\n{evidence_summary or '(none retrieved)'}"
                    ),
                },
            ]
            model = self._llm.complete_structured(messages, CriticModel)
        except Exception:  # noqa: BLE001 — an unavailable critic must not stop the agent
            return CRITIC_UNAVAILABLE
        return CriticReport(
            sufficient=bool(model.sufficient),
            gaps=[str(gap) for gap in model.gaps if str(gap).strip()],
            next_query_hint=str(model.next_query_hint or "").strip(),
            confidence_in_evidence=model.confidence_in_evidence,
        )


# --- tool result rendering -----------------------------------------------


def _truncate(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def corpus_result(hits: list[dict[str, object]], *, limit: int = 600) -> str:
    """Render corpus hits as the compact JSON the model reads.

    Bounded per hit: an unbounded chunk dump would crowd out the
    conversation and make the model's next turn worse, not better.
    """
    if not hits:
        return json.dumps({"hits": [], "note": "No relevant corpus documents found."})
    return json.dumps(
        {
            "hits": [
                {
                    "title": str(hit.get("title") or ""),
                    "source": str(hit.get("source") or ""),
                    "url": hit.get("url"),
                    "score": round(float(hit.get("score") or 0.0), 3),
                    "text": _truncate(str(hit.get("text") or ""), limit),
                }
                for hit in hits
            ]
        }
    )


def web_result(
    answer: str | None,
    results: list[dict[str, object]],
    *,
    limit: int = 600,
) -> str:
    """Render a web-search response as the compact JSON the model reads."""
    payload: dict[str, Any] = {"answer": answer or None, "results": []}
    if not results:
        payload["note"] = "No web results found."
    payload["results"] = [
        {
            "title": str(item.get("title") or ""),
            "url": str(item.get("url") or ""),
            "score": round(float(item.get("score") or 0.0), 3),
            "text": _truncate(str(item.get("text") or ""), limit),
        }
        for item in results
    ]
    return json.dumps(payload)


def tool_error(message: str) -> str:
    """A tool failure as a payload the model can read and react to.

    Returning this instead of raising is what lets the agent carry on: the
    model sees that a search failed and can try a different query, rather
    than the whole investigation dying on one provider timeout.
    """
    return json.dumps({"error": message})


def tool_error_message(payload: str) -> str:
    """The failure inside a payload, or `""` if the tool succeeded.

    Handlers never raise, so the payload *is* the only record of a fault.
    Without this the trace would log a timed-out search as a successful
    one with zero hits, and the operator debugging an unverified claim
    would see nothing wrong with it.
    """
    if not payload.startswith("{"):
        return ""
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError:
        return ""
    if not isinstance(parsed, dict):
        return ""
    error = parsed.get("error")
    return str(error) if isinstance(error, str) else ""


def evidence_summary(evidence: list[dict[str, object]], *, limit: int = 300) -> str:
    """Render the evidence gathered so far for the critic to judge."""
    if not evidence:
        return "(no evidence gathered yet)"
    return "\n\n".join(
        f"[{item.get('source')}] {_truncate(str(item.get('text') or ''), limit)}"
        for item in evidence
    )


# --- the dispatch table --------------------------------------------------

#: Signature every dispatcher shares: `(arguments, **context) -> payload`.
#: `context` carries `tools` (the gateway), `context` (the execution
#: context), `claim`, and `critic`.
ToolHandler = Callable[..., str]


def build_tool_handlers(
    tools: ToolGateway,
    *,
    execution_context: Any,
    claim: str,
    critic: Critic | None,
) -> dict[str, ToolHandler]:
    """The dispatch table for one claim's agent loop.

    Keyed by tool name. A name absent from this table is a tool the mode
    denied, and the caller turns that into a readable refusal rather than
    a `KeyError` — a model inventing a tool it was not offered is
    expected behaviour, not a crash.
    """

    def query_corpus(arguments: dict[str, Any]) -> str:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return tool_error("query_corpus needs a non-empty 'query'.")
        try:
            hits = tools.execute_corpus_search(
                execution_context, query, top_k=int(arguments.get("top_k") or 5)
            )
        except PermissionError:
            # The tool is not in this mode's catalogue, so reaching here
            # means it was dispatched anyway — a wiring bug, not a
            # provider fault. It must stay loud.
            raise
        except Exception as exc:  # noqa: BLE001 — one provider fault must not end the run
            return tool_error(f"query_corpus failed: {exc}")
        return corpus_result(hits)

    def query_web(arguments: dict[str, Any]) -> str:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return tool_error("query_web needs a non-empty 'query'.")
        try:
            response = tools.execute_web_search(
                execution_context,
                query,
                max_results=int(arguments.get("max_results") or 5),
            )
        except PermissionError:
            # A denial means the tool was dispatched outside its mode's
            # catalogue — a wiring bug that must stay loud, unlike the
            # transport faults swallowed below.
            raise
        except Exception as exc:  # noqa: BLE001 — one provider fault must not end the run
            return tool_error(f"query_web failed: {exc}")
        return web_result(
            response.answer,
            [
                {
                    "title": item.title,
                    "url": item.url,
                    "text": item.content,
                    "score": item.score,
                }
                for item in response.results
            ],
        )

    def run_critic(arguments: dict[str, Any]) -> str:
        if critic is None:  # pragma: no cover - the graph always wires one
            return json.dumps(CRITIC_UNAVAILABLE.as_tool_result())
        report = critic.review(
            claim=claim,
            reasoning=str(arguments.get("reasoning") or "").strip(),
            evidence_summary=str(arguments.get("evidence_summary") or "").strip(),
        )
        return json.dumps(report.as_tool_result())

    return {
        TOOL_QUERY_CORPUS: query_corpus,
        TOOL_QUERY_WEB: query_web,
        TOOL_CRITIC: run_critic,
    }
