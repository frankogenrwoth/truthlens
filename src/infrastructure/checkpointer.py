"""Checkpoint construction for runs that may suspend on a human.

Suspending a LangGraph run requires a checkpointer. This module builds the
default one — in memory — and states the allowlist of types the pipeline
threads through the graph, so checkpoint serialization does not degrade
into a deserialization warning (and then a hard failure) as LangGraph
tightens its default.

`InvestigationState` carries domain objects rather than plain JSON
(`ClaimAnalysis`, `Verdict`, `EvidenceDocument`, the enums), so those are
what needs allowlisting. Threads isolate runs, but the saver retains their
data until delete_thread is called or the saver is released. The adapter
deletes completed threads and retains stopped drivers for explicit cancellation
or resumption. These checkpoints never touch disk; a durable checkpointer is
needed when paused runs must outlive the process.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer


#: Domain types the pipeline's shared state carries through a checkpoint.
#: Format is `(module, type name)` pairs, as LangGraph expects.
ALLOWED_CHECKPOINT_TYPES: tuple[tuple[str, ...], ...] = (
    ("src.domain.models", "Claim"),
    ("src.domain.models", "ClaimAnalysis"),
    ("src.domain.models", "ClaimVerdict"),
    ("src.domain.models", "EvidenceDocument"),
    ("src.domain.models", "Investigation"),
    ("src.domain.models", "InvestigationStatus"),
    ("src.domain.models", "RetrievalMode"),
    ("src.domain.models", "SourceReference"),
    ("src.domain.models", "SubClaim"),
    ("src.domain.models", "TextEvidence"),
    ("src.domain.models", "Verdict"),
    ("src.domain.models", "VerdictCategory"),
    ("src.domain.models", "WebSearchResponse"),
    ("src.domain.models", "WebSearchResult"),
)


def build_checkpointer() -> BaseCheckpointSaver:
    """Return the default in-memory checkpointer for interruptible runs."""
    return InMemorySaver(
        serde=JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_CHECKPOINT_TYPES)
    )


def resolve_checkpointer(
    checkpointer: BaseCheckpointSaver | Any | None,
) -> BaseCheckpointSaver:
    """Return `checkpointer`, or a fresh default one when none was given."""
    return checkpointer if checkpointer is not None else build_checkpointer()
