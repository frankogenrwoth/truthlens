"""Retrieval-tool authorization policy derived from `RetrievalMode`.

The application sets the mode; permissions are never chosen by the model.
`ToolPermissions.for_mode` is the single source of truth for which retrieval
capabilities a run may use. The tool gateway enforces them at call time as
defense in depth; the pipeline also omits unauthorized tools from the graph.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.models import RetrievalMode


@dataclass(frozen=True)
class ToolPermissions:
    """Which retrieval tools a run is authorized to invoke."""

    web_search: bool
    corpus_search: bool

    @classmethod
    def for_mode(cls, mode: RetrievalMode) -> ToolPermissions:
        return {
            RetrievalMode.GROUNDED: cls(web_search=True, corpus_search=True),
            RetrievalMode.UNGROUNDED: cls(web_search=True, corpus_search=False),
            RetrievalMode.CORPUS_ONLY: cls(web_search=False, corpus_search=True),
        }[mode]


@dataclass(frozen=True)
class AgentExecutionContext:
    """Per-run execution context. Permissions are derived from `mode`."""

    mode: RetrievalMode

    @property
    def permissions(self) -> ToolPermissions:
        return ToolPermissions.for_mode(self.mode)
