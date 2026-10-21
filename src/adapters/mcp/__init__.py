"""MCP-style interface for TruthLens.

This package adds an MCP server alongside the existing CLI and HTTP API.
It does not replace them: `python -m src "..."` and `POST /api/v1/
investigations` behave exactly as before, and they keep the write path.
What the MCP server adds is a read-only surface another agent can use to
reach TruthLens' evidence and verdicts.

- `schemas` — the tool and resource contracts (the wire format);
- `tools` — the capabilities themselves, mapped from the domain models;
- `server` — the MCP server, its tools, resources and prompt;
- `client` — a thin MCP client used by the demo script and the tests.
"""

from __future__ import annotations

from src.adapters.mcp.client import ServerIdentity, TruthLensMcpClient
from src.adapters.mcp.schemas import (
    MCP_MAX_INPUT_CHARS,
    MCP_MAX_LIST_LIMIT,
    MCP_MAX_TOP_K,
    ClaimVerdictSummary,
    CitationItem,
    CorpusHit,
    CorpusSearchResult,
    EvidenceItem,
    InvestigationListResult,
    InvestigationSummary,
    SourceSummary,
    VerificationResult,
    VerdictSummary,
)
from src.adapters.mcp.server import (
    INSTRUCTIONS,
    SERVER_NAME,
    SERVER_VERSION,
    build_mcp_server,
)
from src.adapters.mcp.tools import (
    DEFAULT_ALLOWED_MODES,
    McpToolError,
    McpToolset,
    parse_allowed_modes,
)

__all__ = [
    "DEFAULT_ALLOWED_MODES",
    "INSTRUCTIONS",
    "MCP_MAX_INPUT_CHARS",
    "MCP_MAX_LIST_LIMIT",
    "MCP_MAX_TOP_K",
    "SERVER_NAME",
    "SERVER_VERSION",
    "ClaimVerdictSummary",
    "CitationItem",
    "CorpusHit",
    "CorpusSearchResult",
    "EvidenceItem",
    "InvestigationListResult",
    "InvestigationSummary",
    "McpToolError",
    "McpToolset",
    "ServerIdentity",
    "SourceSummary",
    "TruthLensMcpClient",
    "VerificationResult",
    "VerdictSummary",
    "build_mcp_server",
    "parse_allowed_modes",
]
