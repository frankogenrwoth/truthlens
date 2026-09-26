"""Composition root — wires concrete implementations and exposes the app.

Entry points:
  - `uvicorn src.main:app`            (HTTP API)
  - `python -m src`                  (CLI)
  - `python -m src --serve`          (HTTP API via uvicorn)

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


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="truthlens", description=APP_NAME)
    parser.add_argument("claim", nargs="?", help="factual claim to verify (CLI mode)")
    parser.add_argument("--serve", action="store_true", help="start the HTTP API")
    parser.add_argument("--reload", action="store_true", help="uvicorn auto-reload")
    parser.add_argument("--host", default=None, help="override APP_HOST")
    parser.add_argument("--port", type=int, default=None, help="override APP_PORT")
    args = parser.parse_args(argv)

    settings = load_settings()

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
    if container.service() is None:
        print("ERROR: Claim-verification workflow is not available — nothing to run.",
              file=sys.stderr)
        sys.exit(1)
    result = container.service().execute(args.claim)
    print(json.dumps(dataclasses.asdict(result), indent=2, default=str))


if __name__ == "__main__":  # pragma: no cover
    main()