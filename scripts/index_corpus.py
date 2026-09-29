"""Index the knowledge corpus into the SQLite vector store (Task 12.3).

Thin CLI shell over the `IndexCorpusUseCase`: parses arguments, wires the
container, and maps usecase errors to exit codes. All orchestration (walking
the corpus directory, incremental hashing, chunking, embedding, persistence,
config-drift guarding) lives in `IndexCorpusUseCase`.

Usage (from the truthlens repo root):

    python scripts/index_corpus.py                  # live embedder (knowledge/)
    python scripts/index_corpus.py --mock           # offline, deterministic
    python scripts/index_corpus.py --corpus-dir X   # custom corpus location
    python scripts/index_corpus.py --force          # rebuild all sources
    python scripts/index_corpus.py --quiet          # summary only
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.application.usecases.index_corpus_usecase import (  # noqa: E402
    IndexConfigError,
    IndexingError,
)
from src.config import load_settings  # noqa: E402
from src.container import Container  # noqa: E402
from src.domain.models import IndexJobResult  # noqa: E402


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Index the knowledge corpus into the SQLite vector store.",
    )
    parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=ROOT / "knowledge",
        help="directory of markdown sources to index (default: knowledge — "
        "corpus/ + processed/ are scanned; raw/ holds no markdown)",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="use the offline MockEmbeddingClient regardless of config",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-embed every source and ignore recorded configuration drift",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="print only the final summary (default is live progress)",
    )
    return parser.parse_args(argv)


def _rule(char: str = "─", width: int = 64) -> str:
    return char * width


def _make_progress_printer(*, quiet: bool, provider: str, db_path: str):
    """Return an ``on_progress`` callback that prints live indexer status."""

    def on_progress(event: str, **payload: object) -> None:
        if quiet and event != "done":
            return

        if event == "start":
            print(_rule("═"))
            print("TruthLens corpus indexer")
            print(_rule("═"))
            print(f"  provider    : {provider}")
            print(f"  model       : {payload.get('model')}")
            print(f"  dimensions  : {payload.get('dimensions')}")
            print(f"  corpus      : {payload.get('corpus_dir')}")
            print(f"  store       : {db_path}")
            print(f"  force       : {payload.get('force')}")
            print(f"  sources     : {payload.get('total_sources')}")
            print(_rule())
            sys.stdout.flush()
            return

        if event == "source_start":
            index = payload.get("index")
            total = payload.get("total")
            path = payload.get("path")
            chunks = payload.get("chunk_count")
            resume_from = int(payload.get("resume_from") or 0)
            resuming = bool(payload.get("resuming"))
            source_id = payload.get("source_id") or "—"
            title = payload.get("title") or ""
            label = f"{source_id}"
            if title:
                label = f"{source_id} · {title}"
            action = "resuming " if resuming else "embedding"
            print(f"[{index}/{total}] {action}  {path}")
            print(f"           {label}")
            if resuming:
                print(
                    f"           resume from chunk {resume_from}/{chunks} "
                    "(already-written chunks are kept)",
                    flush=True,
                )
            else:
                print(
                    f"           chunks: 0/{chunks} "
                    "(each chunk is written to the DB as soon as it embeds)",
                    flush=True,
                )
            return

        if event == "embed_progress":
            done = int(payload.get("done") or 0)
            chunks = int(payload.get("chunk_count") or 0)
            print(
                f"\r           chunks: {done}/{chunks}",
                end="",
                flush=True,
            )
            return

        if event == "source_done":
            total_chunks = payload.get("chunk_count")
            newly = payload.get("newly_written", total_chunks)
            resumed = " (resumed)" if payload.get("resumed") else ""
            print(
                f"\r           chunks: {total_chunks}/{total_chunks} — "
                f"wrote {newly} new{resumed}          "
            )
            sys.stdout.flush()
            return

        if event == "source_skip":
            reason = payload.get("reason")
            print(
                f"[{payload.get('index')}/{payload.get('total')}] "
                f"skip       {payload.get('path')}  ({reason})"
            )
            sys.stdout.flush()
            return

        if event == "done":
            result = payload.get("result")
            assert isinstance(result, IndexJobResult)
            print(_rule())
            print("Summary")
            print(_rule())
            print(f"  model           : {payload.get('model')}")
            print(f"  dimensions      : {payload.get('dimensions')}")
            print(f"  embedded        : {result.embedded_sources} source(s)")
            print(f"  skipped         : {result.skipped_sources} source(s)")
            print(f"  chunks written  : {result.inserted_chunks}")
            print(f"  pruned          : {result.pruned_sources} stale source(s)")
            print(f"  store total     : {result.total_chunks} chunk(s)")
            print(f"  db              : {db_path}")
            print(_rule("═"))
            sys.stdout.flush()

    return on_progress


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    settings = load_settings()
    if args.mock:
        settings = dataclasses.replace(settings, embedding_provider="mock")

    container = Container()
    container.settings.override(settings)

    corpus_dir = args.corpus_dir.resolve()
    on_progress = _make_progress_printer(
        quiet=args.quiet,
        provider=settings.embedding_provider,
        db_path=settings.embedding_db_path,
    )

    try:
        result = container.indexer().execute(
            corpus_dir,
            force=args.force,
            on_progress=on_progress,
        )
    except IndexConfigError as exc:
        sys.exit(
            f"{settings.embedding_db_path} was indexed with a different "
            f"configuration: {exc}"
        )
    except IndexingError as exc:
        sys.exit(str(exc))
    except ValueError as exc:
        sys.exit(str(exc))

    if args.quiet:
        print(
            f"done: {result.embedded_sources} source(s) embedded, "
            f"{result.skipped_sources} skipped, {result.inserted_chunks} chunk(s) "
            f"written, {result.pruned_sources} stale source(s) pruned; "
            f"{result.total_chunks} chunk(s) in {settings.embedding_db_path}"
        )


if __name__ == "__main__":
    main()
