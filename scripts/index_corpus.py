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

By default the whole `knowledge/` tree is indexed: `corpus/` demo sources and
`processed/` converted sources. `raw/` holds original downloads (html/pdf, no
markdown), so it is skipped automatically.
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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    settings = load_settings()
    if args.mock:
        settings = dataclasses.replace(settings, embedding_provider="mock")

    container = Container()
    container.settings.override(settings)

    corpus_dir = args.corpus_dir.resolve()
    try:
        result = container.indexer().execute(corpus_dir, force=args.force)
    except IndexConfigError as exc:
        sys.exit(f"{settings.embedding_db_path} was indexed with a different "
                 f"configuration: {exc}")
    except IndexingError as exc:
        sys.exit(str(exc))
    except ValueError as exc:
        sys.exit(str(exc))

    print(
        f"\ndone: {result.embedded_sources} source(s) embedded, "
        f"{result.skipped_sources} skipped, {result.inserted_chunks} chunk(s) "
        f"written, {result.pruned_sources} stale source(s) pruned; "
        f"{result.total_chunks} chunk(s) in {settings.embedding_db_path}"
    )


if __name__ == "__main__":
    main()
