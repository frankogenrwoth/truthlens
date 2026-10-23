"""Configuration — reads .env, exposes typed Settings.

This module is part of the composition root (`infrastructure`-adjacent)
and depends on nothing else in the application.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv is declared in requirements
    load_dotenv = None


ROOT_DIR = Path(__file__).resolve().parents[1]


def _load_env_file(path: Path | str) -> None:
    if load_dotenv is not None and Path(path).exists():
        load_dotenv(Path(path))


@dataclass(frozen=True)
class AgentBudget:
    """The bounds on one claim's agent loop.

    Bundled into one frozen value so the agent node takes a single
    dependency rather than a dozen integers, and so a test can build a
    deliberately tiny budget (`AgentBudget(max_iterations=1)`) without
    constructing a whole `Settings`.

    Every field is a hard stop, not an advisory hint: the loop returns a
    verdict once any of them is reached, so a budget that is too small
    produces a shallower investigation rather than a hung one.
    """

    max_iterations: int = 5
    max_tool_calls: int = 8
    max_corpus_queries: int = 3
    max_web_queries: int = 3
    no_progress_patience: int = 1
    max_claims_per_text: int = 6
    evidence_threshold: float = 0.7
    critic_enabled: bool = True
    max_input_chars: int = 20_000
    graph_recursion_limit: int = 25

    @classmethod
    def from_settings(cls, settings: Settings) -> AgentBudget:
        """Build a budget from application settings.

        `allowed_tools` is absent on purpose: it narrows the tool
        *catalogue* (`agent_tools.build_tool_specs`) rather than bounding
        the loop, so it is threaded to the graph separately.
        """
        return cls(
            max_iterations=max(1, settings.max_iterations),
            max_tool_calls=max(1, settings.max_tool_calls),
            max_corpus_queries=max(1, settings.max_corpus_queries),
            max_web_queries=max(1, settings.max_search_queries),
            no_progress_patience=max(1, settings.no_progress_patience),
            max_claims_per_text=max(1, settings.max_claims_per_text),
            evidence_threshold=settings.evidence_threshold,
            critic_enabled=settings.critic_enabled,
            max_input_chars=max(1, settings.max_input_chars),
            graph_recursion_limit=max(1, settings.graph_recursion_limit),
        )


@dataclass(frozen=True)
class Settings:
    """Typed application configuration, sourced from environment/.env."""

    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    cors_origins: list[str] = field(default_factory=lambda: ["http://localhost:3000"])

    llm_provider: str = "mock"
    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    model_name: str = "gemini-3.5-flash-lite"
    model_temperature: float = 0.1
    model_max_tokens: int = 1024

    embedding_provider: str = "mock"
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 3072
    embedding_db_path: str = str(ROOT_DIR / "embeddings.db")

    search_provider: str = "mock"
    tavily_api_key: str = ""

    # --- Agent loop budget (per claim) ---
    #
    # These were declared but never read until the agent loop landed; they
    # now bound one claim's tool-calling loop, and every one of them is a
    # hard stop rather than an advisory hint.
    max_iterations: int = 5  # model turns per claim
    max_tool_calls: int = 8  # total tool calls per claim
    max_corpus_queries: int = 3  # query_corpus calls per claim
    max_search_queries: int = 3  # query_web calls per claim
    no_progress_patience: int = 1  # iterations with no new evidence tolerated
    max_claims_per_text: int = 6  # claims extracted before the rest are dropped
    evidence_threshold: float = 0.7  # mean retrieval score treated as strong
    critic_enabled: bool = True  # whether the critic tool is offered
    max_input_chars: int = 20_000  # input text cap; the rest is truncated
    graph_recursion_limit: int = 25  # LangGraph superstep backstop

    # Operator-level narrowing of the tool catalogue. This can only ever
    # remove a tool `RetrievalMode` already permits, never add one.
    allowed_tools: list[str] = field(
        default_factory=lambda: ["query_corpus", "query_web", "critic"]
    )

    # Human approval before side-effecting tools (currently `store_document`).
    # When true, an interactive run asks the operator to confirm each write;
    # unattended runs cannot be asked and proceed on the gate's default.
    tool_approval_required: bool = False

    # --- MCP-style interface ---
    #
    # The MCP server is an additional, read-only surface: it can verify a
    # claim and read stored cases, but it cannot write. These settings
    # narrow what a client may ask it for. `mcp_allowed_modes` defaults to
    # the controlled corpus alone, so an MCP client triggers no outbound
    # web call unless the operator opts in.
    mcp_allowed_modes: list[str] = field(default_factory=lambda: ["corpus-only"])
    mcp_max_top_k: int = 10
    mcp_max_list_limit: int = 50
    mcp_call_timeout_seconds: float = 120.0
    mcp_expose_stored_investigations: bool = True

    # Transport used by `python -m src --mcp`. stdio is the local default;
    # a hosted deployment must use streamable-http so the endpoint is
    # reachable over the network.
    mcp_transport: str = "stdio"
    mcp_http_path: str = "/mcp"
    mcp_stateless_http: bool = True
    # Render terminates TLS in front of the process and forwards a public
    # Host header, so the SDK's localhost-only DNS-rebinding allow-list
    # would reject every request. Operators can turn protection back on
    # when they front the service with a known host.
    mcp_dns_rebinding_protection: bool = False
    # Optional bearer token for the public HTTP endpoint. Without it the
    # MCP surface is unauthenticated, which is fine for a short demo but
    # not for an endpoint holding a paid model key.
    mcp_api_key: str = ""

    # --- Content guardrail ---
    # The guardrail runs before claim extraction to reject inappropriate
    # submissions early. It uses an LLM call to classify content.
    guardrail_enabled: bool = True

    sqlite_path: str = "data/truthlens.db"

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


def load_settings(env_file: Path | str | None = None) -> Settings:
    """Build Settings from environment variables (and optional .env file)."""
    if env_file is None:
        env_file = ROOT_DIR / ".env"
    _load_env_file(env_file)

    def _bool(value: str | None, default: bool) -> bool:
        if value is None:
            return default
        return value.strip().lower() in {"1", "true", "yes", "on"}

    def _int(value: str | None, default: int) -> int:
        return int(value) if value else default

    def _float(value: str | None, default: float) -> float:
        return float(value) if value else default

    def _list(value: str | None, default: list[str]) -> list[str]:
        if not value:
            return default
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = [item.strip() for item in value.split(",") if item.strip()]
        return [str(item) for item in parsed]

    def _root_relative(value: str) -> str:
        """Resolve a relative data path against the repo root.

        Used for the vector store so `embeddings.db` always lives at the
        project root regardless of the process working directory.
        """
        path = Path(value)
        if not path.is_absolute():
            path = ROOT_DIR / path
        return str(path)

    api_key = (
        os.getenv("LLM_API_KEY")
        or os.getenv("GEMINI_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or ""
    )
    provider = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
    if provider != "mock" and not api_key:
        provider = "mock"  # offline fallback when no key is configured

    return Settings(
        app_env=os.getenv("APP_ENV", "development"),
        app_host=os.getenv("APP_HOST", "0.0.0.0"),
        # Render and most PaaS providers inject PORT; APP_PORT remains the
        # local override and the fallback when PORT is absent.
        app_port=_int(os.getenv("PORT") or os.getenv("APP_PORT"), 8000),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        cors_origins=_list(os.getenv("CORS_ORIGINS"), ["http://localhost:3000"]),
        llm_provider=provider,
        llm_api_key=api_key,
        llm_base_url=os.getenv(
            "LLM_BASE_URL",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
        ),
        model_name=os.getenv("MODEL_NAME", "gemini-3.5-flash-lite"),
        model_temperature=_float(os.getenv("MODEL_TEMPERATURE"), 0.1),
        model_max_tokens=_int(os.getenv("MODEL_MAX_TOKENS"), 1024),
        embedding_provider=provider,
        embedding_model=os.getenv("EMBEDDING_MODEL", "gemini-embedding-2"),
        embedding_dimensions=_int(os.getenv("EMBEDDING_DIMENSIONS"), 3072),
        embedding_db_path=_root_relative(os.getenv("EMBEDDING_DB_PATH", "embeddings.db")),
        search_provider=(
            "tavily"
            if (os.getenv("TAVILY_API_KEY") or "").strip()
            else "mock"
        ),
        tavily_api_key=os.getenv("TAVILY_API_KEY", ""),
        max_iterations=_int(os.getenv("MAX_ITERATIONS"), 5),
        max_tool_calls=_int(os.getenv("MAX_TOOL_CALLS"), 8),
        max_corpus_queries=_int(os.getenv("MAX_CORPUS_QUERIES"), 3),
        max_search_queries=_int(os.getenv("MAX_SEARCH_QUERIES"), 3),
        no_progress_patience=_int(os.getenv("NO_PROGRESS_PATIENCE"), 1),
        max_claims_per_text=_int(os.getenv("MAX_CLAIMS_PER_TEXT"), 6),
        evidence_threshold=_float(os.getenv("EVIDENCE_THRESHOLD"), 0.7),
        critic_enabled=_bool(os.getenv("CRITIC_ENABLED"), True),
        max_input_chars=_int(os.getenv("MAX_INPUT_CHARS"), 20_000),
        graph_recursion_limit=_int(os.getenv("GRAPH_RECURSION_LIMIT"), 25),
        allowed_tools=_list(
            os.getenv("ALLOWED_TOOLS"), ["query_corpus", "query_web", "critic"]
        ),
        tool_approval_required=_bool(os.getenv("TOOL_APPROVAL_REQUIRED"), False),
        mcp_allowed_modes=_list(os.getenv("MCP_ALLOWED_MODES"), ["corpus-only"]),
        mcp_max_top_k=_int(os.getenv("MCP_MAX_TOP_K"), 10),
        mcp_max_list_limit=_int(os.getenv("MCP_MAX_LIST_LIMIT"), 50),
        mcp_call_timeout_seconds=_float(os.getenv("MCP_CALL_TIMEOUT_SECONDS"), 120.0),
        mcp_expose_stored_investigations=_bool(
            os.getenv("MCP_EXPOSE_STORED_INVESTIGATIONS"), True
        ),
        mcp_transport=os.getenv("MCP_TRANSPORT", "stdio").strip().lower(),
        mcp_http_path=os.getenv("MCP_HTTP_PATH", "/mcp"),
        mcp_stateless_http=_bool(os.getenv("MCP_STATELESS_HTTP"), True),
        mcp_dns_rebinding_protection=_bool(
            os.getenv("MCP_DNS_REBINDING_PROTECTION"), False
        ),
        mcp_api_key=os.getenv("MCP_API_KEY", "").strip(),
        guardrail_enabled=_bool(os.getenv("GUARDRAIL_ENABLED"), True),
        sqlite_path=os.getenv("DATABASE_URL", "data/truthlens.db")
        .replace("sqlite:///", "", 1),
    )
