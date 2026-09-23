"""Index the knowledge corpus into the SQLite vector store (Task 12.3).

Walks a corpus directory of markdown files, chunks each file through the
shared chunker stub (src/utils/chunking.py, owned by Task 12.2), embeds
each chunk via the container's `embeddings` provider (Gemini Embedding 2,
or the offline mock with `--mock`), and persists vectors + chunk text to
the SQLite embedding store (SqliteEmbeddingStore in
src/infrastructure/persistence.py).

Only files whose content changed since the last run are re-embedded;
`--force` rebuilds every source. The store records its index configuration
(model, dimensions) and refuses to mix incompatible configurations
without `--force`, since embedding spaces are model-specific.

Usage (from the truthlens repo root):

    python scripts/index_corpus.py                  # live embedder
    python scripts/index_corpus.py --mock           # offline, deterministic
    python scripts/index_corpus.py --corpus-dir X   # custom corpus location
    python scripts/index_corpus.py --force          # rebuild all sources
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import load_settings  # noqa: E402
from src.container import Container  # noqa: E402
from src.infrastructure.persistence import SqliteEmbeddingStore  # noqa: E402
from src.utils.chunking import chunk_markdown  # noqa: E402

CONFIG_KEYS = ("model", "dimensions")

DB_PATH = ROOT / "embeddings.db"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Index the knowledge corpus into the SQLite vector store.",
    )
    parser.add_argument(
        "--corpus-dir",
        type=Path,
        default=ROOT / "knowledge" / "processed",
        help="directory of processed markdown sources to index (default: knowledge/processed)",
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


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _check_config(
    store: SqliteEmbeddingStore, *, force: bool, model: str, dimensions: int
) -> None:
    meta = store.get_meta()
    if not meta or force:
        return
    current = {
        "model": model,
        "dimensions": str(dimensions),
    }
    drift = {
        key: (meta[key] if key in meta else "<missing>")
        for key in CONFIG_KEYS
        if current[key] != meta.get(key)
    }
    if drift:
        sys.exit(
            "embeddings.db was indexed with a different configuration, but a new "
            f"one was requested: {drift}. Embedding spaces are not interoperable "
            "across models — re-run with --force to rebuild every embedding."
        )


def main() -> None:
    args = _parse_args()
    settings = load_settings()

    corpus_dir = args.corpus_dir.resolve()
    if not corpus_dir.is_dir():
        sys.exit(f"corpus directory not found: {corpus_dir}")

    if args.mock:
        settings = dataclasses.replace(settings, embedding_provider="mock")

    container = Container()
    container.settings.override(settings)
    client = container.embeddings()

    files = sorted(p for p in corpus_dir.rglob("*.md") if p.is_file())
    if not files:
        print(f"no .md files found under {corpus_dir} — nothing to index")
        return

    model = getattr(client, "model", settings.embedding_model)
    dimensions = getattr(client, "dimensions", settings.embedding_dimensions)

    with SqliteEmbeddingStore(DB_PATH) as store:
        _check_config(store, force=args.force, model=model, dimensions=dimensions)

        known = {} if args.force else store.file_hashes()
        embedded_sources = 0
        skipped_sources = 0
        inserted_chunks = 0
        now_utc = datetime.now(timezone.utc).isoformat()

        for path in files:
            relative = path.relative_to(corpus_dir).as_posix()
            text = path.read_text(encoding="utf-8")
            content_hash = _content_hash(text)

            if known.get(relative) == content_hash:
                print(f"-> {relative}: unchanged, skip", flush=True)
                skipped_sources += 1
                continue

            chunks = chunk_markdown(text)
            if not chunks:
                print(f"-> {relative}: empty file, skip", flush=True)
                skipped_sources += 1
                continue

            vectors = client.embed_many(chunks)
            rows = [
                {
                    "heading_path": "",
                    "chunk_index": index,
                    "text": chunk,
                    "embedding": vectors[index],
                }
                for index, chunk in enumerate(chunks)
            ]
            store.replace_source(
                source=relative,
                content_hash=content_hash,
                rows=rows,
                model=model,
                dimensions=dimensions,
                indexed_at=now_utc,
            )
            embedded_sources += 1
            inserted_chunks += len(rows)
            print(f"-> {relative}: embedded {len(rows)} chunk(s)", flush=True)

        live_sources = {p.relative_to(corpus_dir).as_posix() for p in files}
        pruned = store.delete_sources_not_in(live_sources)
        store.set_meta(
            model=model,
            dimensions=dimensions,
            corpus_dir=str(corpus_dir),
        )
        total = store.count()

    print(
        f"\ndone: {embedded_sources} source(s) embedded, "
        f"{skipped_sources} skipped, {inserted_chunks} chunk(s) written, "
        f"{pruned} stale source(s) pruned; {total} chunk(s) in {DB_PATH}"
    )


if __name__ == "__main__":
    main()

