"""Measure the local engine on a synthetic ledger.

The hash embedding space is used by default so the numbers describe storage,
FTS, vector search, and the semantic grid rather than a particular model's
latency. Pass --provider ollama --model <embedding-model> to use a local model.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import tempfile
import time
from pathlib import Path
from typing import Any

from atwintology.config import load_config
from atwintology.lexicon import LexiconService
from atwintology.retrieval import RetrievalService


def _run(args: argparse.Namespace) -> dict[str, Any]:
    provider = args.provider
    if provider == "hash":
        model = f"hash-{args.dim}"
    else:
        model = args.model or os.environ.get("ATWINTOLOGY_EMBED_MODEL", "")
    with tempfile.TemporaryDirectory(prefix="atwintology-bench-") as directory:
        home = Path(directory)
        config = load_config(
            home=home,
            env={
                "ATWINTOLOGY_HOME": str(home),
                "ATWINTOLOGY_EMBED_PROVIDER": provider,
                "ATWINTOLOGY_EMBED_MODEL": model,
                "ATWINTOLOGY_LLM_PROVIDER": "none",
                "ATWINTOLOGY_HASH_DIM": str(args.dim),
                "ATWINTOLOGY_CLARIFY_MIN": "1.0",
            },
        )
        service = LexiconService(config)
        retrieval = RetrievalService(service)
        random.seed(args.seed)
        base = 1_800_000_000_000
        try:
            started = time.perf_counter()
            for index in range(args.terms):
                service.define(
                    owner="bench",
                    term=f"term{index}",
                    definition=(
                        f"a distinct meaning about topic {index % 197} "
                        f"shared by speaker {index % 89}"
                    ),
                    observed_at=base + index * 1000,
                )
            define_seconds = time.perf_counter() - started

            started = time.perf_counter()
            for index in range(args.observations):
                selected = random.sample(range(args.terms), min(4, args.terms))
                text = " ".join(f"term{value}" for value in selected)
                service.ingest(
                    owner="bench",
                    text=text,
                    observed_at=base - (args.observations - index) * 60_000,
                )
            ingest_seconds = time.perf_counter() - started

            started = time.perf_counter()
            grid = retrieval.grid("bench")
            grid_seconds = time.perf_counter() - started

            queries = [
                f"meaning topic {index % 197}"
                for index in range(args.queries)
            ]
            started = time.perf_counter()
            retrieval.search("bench", query=queries[0], limit=20)
            first_search = time.perf_counter() - started
            started = time.perf_counter()
            for query in queries:
                retrieval.search("bench", query=query, limit=20)
            search_seconds = time.perf_counter() - started

            started = time.perf_counter()
            overview = retrieval.overview("bench")
            overview_seconds = time.perf_counter() - started

            database_bytes = config.db_path.stat().st_size if config.db_path.exists() else 0
            rss_mb = None
            try:
                import psutil

                rss_mb = round(psutil.Process().memory_info().rss / 1024 / 1024, 1)
            except Exception:  # optional measurement only
                pass
            return {
                "terms": args.terms,
                "observations": args.observations,
                "queries": args.queries,
                "embedding": {
                    "provider": service.models.spec.provider,
                    "model": service.models.spec.model,
                    "dim": service.models.spec.dim,
                },
                "checks": {
                    "grid_count": grid["count"],
                    "grid_dimensions": [grid["width"], grid["height"]],
                    "overview_terms": overview["counts"]["terms"],
                    "overview_uses": overview["counts"]["uses"],
                },
                "seconds": {
                    "define": round(define_seconds, 3),
                    "ingest": round(ingest_seconds, 3),
                    "grid": round(grid_seconds, 3),
                    "search_first": round(first_search, 3),
                    "search_all": round(search_seconds, 3),
                    "overview": round(overview_seconds, 3),
                },
                "rates": {
                    "define_per_second": round(args.terms / max(define_seconds, 1e-9), 1),
                    "ingest_per_second": round(
                        args.observations / max(ingest_seconds, 1e-9), 1
                    ),
                    "search_ms": round(1000 * search_seconds / max(args.queries, 1), 2),
                },
                "database_bytes": database_bytes,
                "rss_mb": rss_mb,
                "machine": {
                    "python": platform.python_version(),
                    "platform": platform.platform(),
                    "processor": platform.processor(),
                },
            }
        finally:
            service.db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--terms", type=int, default=2000)
    parser.add_argument("--observations", type=int, default=2000)
    parser.add_argument("--queries", type=int, default=50)
    parser.add_argument("--dim", type=int, default=256)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--provider",
        choices=("hash", "auto", "ollama", "openai"),
        default="hash",
        help="hash is deterministic overhead; the others use a configured model",
    )
    parser.add_argument("--model", default=None, help="embedding model for a non-hash provider")
    args = parser.parse_args()
    result = _run(args)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
