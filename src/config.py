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

    max_iterations: int = 5
    max_search_queries: int = 3
    allowed_tools: list[str] = field(
        default_factory=lambda: ["search_web", "query_corpus"]
    )

    # Human approval before side-effecting tools (currently `store_document`).
    # When true, an interactive run asks the operator to confirm each write;
    # unattended runs cannot be asked and proceed on the gate's default.
    tool_approval_required: bool = False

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
        app_port=_int(os.getenv("APP_PORT"), 8000),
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
        max_search_queries=_int(os.getenv("MAX_SEARCH_QUERIES"), 3),
        allowed_tools=_list(
            os.getenv("ALLOWED_TOOLS"), ["search_web", "query_corpus"]
        ),
        tool_approval_required=_bool(os.getenv("TOOL_APPROVAL_REQUIRED"), False),
        sqlite_path=os.getenv("DATABASE_URL", "data/truthlens.db")
        .replace("sqlite:///", "", 1),
    )