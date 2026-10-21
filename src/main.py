"""Composition root — wires concrete implementations and exposes the app.

Entry points:
  - `uvicorn src.main:app`            (HTTP API)
  - `python -m src`                  (CLI)
  - `python -m src --serve`          (HTTP API via uvicorn)
  - `python -m src --mcp`            (MCP server over stdio)

No business logic lives here; this module only constructs and wires
concrete objects (the "composition root").
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from src.adapters.api.router import build_api_router
from src.config import Settings, load_settings
from src.container import Container
from src.domain.models import RetrievalMode
from src.infrastructure.user_interaction import (
    ConsoleUserInteraction,
    NonInteractiveUserInteraction,
)

APP_NAME = "TruthLens"
API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        settings = load_settings()

    container = Container()
    container.settings.override(settings)

    app = FastAPI(
        title=APP_NAME,
        description="An explainable multi-source agent for claim verification.",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(build_api_router(container))

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    return app


app = create_app()


def _format_claim_verdict(claim_verdict) -> list[str]:
    """One sub-claim's verdict, its assessment and where it came from."""
    lines: list[str] = []
    confidence = (
        f" ({claim_verdict.verdict.confidence:.2f})"
        if claim_verdict.verdict.confidence is not None
        else ""
    )
    lines.append(
        f"  {claim_verdict.verdict.category.value.upper()}{confidence}"
        f"  {claim_verdict.sub_claim.text}"
    )
    if claim_verdict.assessment:
        lines.append(f"      {claim_verdict.assessment}")
    sources: list[str] = []
    for item in claim_verdict.evidence:
        label = item.source or "source"
        if label not in sources:
            sources.append(label)
    if sources:
        lines.append(f"      evidence from: {', '.join(sources)}")
    # Always shown when the loop stopped on a budget or an outage: a verdict
    # reached without the search it wanted is weaker, and the reader cannot
    # tell from the category alone.
    if claim_verdict.stop_reason not in {"final_answer", ""}:
        lines.append(f"      note: stopped on {claim_verdict.stop_reason}")
    return lines


def _format_investigation(result) -> str:
    """Render a human-readable investigation report.

    A submission is now split into sub-claims and each one is judged on its
    own, so the report leads with those verdicts rather than with a single
    aggregate: a reader asking "is this text true" needs to see which
    specific assertions held and which did not, and the aggregate category
    alone ("MIXED") says nothing about either.
    """
    lines: list[str] = []
    rule = "─" * 64
    lines.append("═" * 64)
    lines.append("TruthLens investigation report")
    lines.append("═" * 64)
    lines.append(f"Text      : {result.claim.text}")
    lines.append(f"Mode      : {result.mode.value}")
    lines.append(f"Status    : {result.status.value}")
    lines.append(f"Steps     : {result.steps_taken}")
    if result.text_evidence is not None and result.text_evidence.truncated:
        # Never silently: a verdict about a truncated text is a verdict
        # about part of it.
        lines.append(
            f"Truncated : yes ({result.text_evidence.char_count} chars "
            f"-> {len(result.text_evidence.text)} kept)"
        )
    if result.sub_claims:
        lines.append(rule)
        lines.append(f"Claims ({len(result.sub_claims)})")
        lines.append(rule)
        for claim in result.sub_claims:
            lines.append(f"  {claim.claim_id}. {claim.text}")
    if result.claim_verdicts:
        lines.append(rule)
        lines.append("Per-claim verdicts")
        lines.append(rule)
        for claim_verdict in result.claim_verdicts:
            lines.extend(_format_claim_verdict(claim_verdict))
    if result.analysis is not None:
        lines.append(rule)
        lines.append("Analysis")
        lines.append(rule)
        if result.analysis.claim_summary:
            lines.append(f"Summary   : {result.analysis.claim_summary}")
        if result.analysis.entities:
            lines.append(f"Entities  : {', '.join(result.analysis.entities)}")
        if result.analysis.propositions:
            lines.append("Propositions:")
            for item in result.analysis.propositions:
                lines.append(f"  • {item}")
    if result.evidence:
        lines.append(rule)
        lines.append("Evidence")
        lines.append(rule)
        for index, item in enumerate(result.evidence, start=1):
            lines.append(f"  [{index}] [{item.source}] {item.title}")
            if item.url:
                lines.append(f"      {item.url}")
            preview = (item.text or "").strip().replace("\n", " ")
            if len(preview) > 160:
                preview = preview[:157] + "..."
            if preview:
                lines.append(f"      {preview}")
    if result.verdict is not None:
        lines.append(rule)
        lines.append("Verdict")
        lines.append(rule)
        lines.append(f"Category  : {result.verdict.category.value.upper()}")
        if result.verdict.confidence is not None:
            lines.append(f"Confidence: {result.verdict.confidence:.2f}")
        if result.verdict.explanation:
            lines.append("Explanation:")
            lines.append(f"  {result.verdict.explanation}")
        if result.verdict.citations:
            lines.append("Citations:")
            for index, citation in enumerate(result.verdict.citations, start=1):
                meta = citation.metadata or {}
                source_id = meta.get("source_id", "")
                title = citation.title or meta.get("title", "untitled")
                org = meta.get("source_org", "")
                url = citation.url or meta.get("source_url") or ""
                lines.append(f"  [{index}] {title}")
                if source_id or org:
                    lines.append(
                        f"      id={source_id or '—'}  org={org or '—'}"
                    )
                if url:
                    lines.append(f"      {url}")
                if citation.provenance:
                    lines.append(f"      provenance: {citation.provenance}")
    else:
        lines.append(rule)
        lines.append("Verdict   : (none)")
    lines.append("═" * 64)
    return "\n".join(lines)


def _run_mcp_server(settings: Settings) -> None:
    """Run the MCP server over stdio.

    From this point on stdout belongs to the protocol, so nothing is
    written there: diagnostics go to stderr. The interaction port is
    pinned to the non-interactive implementation — a server that asked a
    question on stdin would corrupt the stream it is speaking on.
    """
    container = Container()
    container.settings.override(settings)
    container.user_interaction.override(NonInteractiveUserInteraction())
    try:
        server = container.mcp_server()
    except ValueError as exc:
        # A misconfigured allow-list is an operator error, not a client
        # error, so it is reported and the process stops.
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
    server.run()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="truthlens", description=APP_NAME)
    parser.add_argument("claim", nargs="?", help="factual claim to verify (CLI mode)")
    parser.add_argument("--serve", action="store_true", help="start the HTTP API")
    parser.add_argument("--reload", action="store_true", help="uvicorn auto-reload")
    parser.add_argument("--host", default=None, help="override APP_HOST")
    parser.add_argument("--port", type=int, default=None, help="override APP_PORT")
    parser.add_argument(
        "--report",
        action="store_true",
        help=(
            "print the human-readable report instead of the raw "
            "investigation JSON (a CLI run prints raw JSON by default)"
        ),
    )
    parser.add_argument(
        "--mode",
        choices=[m.value for m in RetrievalMode],
        default=RetrievalMode.GROUNDED.value,
        help=(
            "evidence workflow: grounded (corpus+web), ungrounded (web only), "
            "corpus-only (corpus only)"
        ),
    )
    parser.add_argument(
        "--approve-tools",
        dest="approve_tools",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "ask before running side-effecting tools such as saving the "
            "investigation (default: TOOL_APPROVAL_REQUIRED)"
        ),
    )
    parser.add_argument(
        "--mcp",
        action="store_true",
        help=(
            "run as an MCP server over stdio instead of running a claim "
            "(read-only surface: verify a claim, search the corpus, read "
            "stored cases)"
        ),
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.approve_tools is not None:
        settings = dataclasses.replace(
            settings, tool_approval_required=args.approve_tools
        )

    # The MCP server speaks JSON-RPC over stdout, so it is checked before
    # the HTTP branch: an MCP client starts this process with piped
    # stdin, and `not sys.stdin.isatty()` would otherwise send it to
    # uvicorn.
    if args.mcp:
        _run_mcp_server(settings)
        return

    if args.serve or (args.claim is None and not sys.stdin.isatty()):
        import uvicorn

        uvicorn.run(
            "src.main:app",
            host=args.host or settings.app_host,
            port=args.port or settings.app_port,
            reload=args.reload,
            log_level=settings.log_level.lower(),
        )
        return

    if args.claim is None:
        parser.print_help()
        return

    container = Container()
    container.settings.override(settings)
    # A CLI run has a terminal to prompt on, so side-effecting tools may
    # ask for approval. The container default stays non-interactive because
    # the same container backs the HTTP server.
    container.user_interaction.override(ConsoleUserInteraction())
    if container.service() is None:
        print("ERROR: Claim-verification workflow is not available — nothing to run.",
              file=sys.stderr)
        sys.exit(1)
    result = container.service().execute(
        args.claim,
        mode=RetrievalMode(args.mode),
    )
    # Raw JSON by default, report on request. The formatter is a lossy view:
    # it drops `stop_reason`, `tool_calls` and the raw text, which are what
    # you actually need while tuning the agent's budgets. `--report` is still
    # there for when a human is the reader.
    if args.report:
        print(_format_investigation(result))
    else:
        print(json.dumps(dataclasses.asdict(result), indent=2, default=str))


if __name__ == "__main__":  # pragma: no cover
    main()