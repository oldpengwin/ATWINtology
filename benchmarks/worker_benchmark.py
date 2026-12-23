"""Compare direct ingest with the durable inbox and background worker.

The queue makes the producer wait only for validation and one durable insert.
The worker still performs the full ingest. The two stores start from the same
empty state so the comparison is not contaminated by terms created in one arm.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import tempfile
import time
from pathlib import Path
from typing import Any

from atwintology.config import load_config
from atwintology.lexicon import LexiconService
from atwintology.worker import LexiconWorker


def _service(home: Path, dim: int) -> LexiconService:
    config = load_config(
        home=home,
        env={
            "ATWINTOLOGY_HOME": str(home),
            "ATWINTOLOGY_EMBED_PROVIDER": "hash",
            "ATWINTOLOGY_LLM_PROVIDER": "none",
            "ATWINTOLOGY_HASH_DIM": str(dim),
            "ATWINTOLOGY_CLARIFY_MIN": "1.0",
        },
    )
    return LexiconService(config)


def _run(args: argparse.Namespace) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="atwintology-direct-bench-") as direct_home:
        with tempfile.TemporaryDirectory(prefix="atwintology-queue-bench-") as queue_home:
            direct = _service(Path(direct_home), args.dim)
            queued_service = _service(Path(queue_home), args.dim)
            random.seed(args.seed)
            base = 1_800_000_000_000
            texts = [
                " ".join(
                    f"term{value}"
                    for value in random.sample(
                        range(args.terms), min(4, args.terms)
                    )
                )
                for _ in range(args.observations)
            ]
            try:
                started = time.perf_counter()
                for index, text in enumerate(texts):
                    direct.ingest(
                        owner="bench",
                        text=text,
                        observed_at=base + index * 1000,
                    )
                direct_seconds = time.perf_counter() - started

                started = time.perf_counter()
                receipts = [
                    queued_service.enqueue_ingest(
                        owner="bench",
                        text=text,
                        observed_at=base + index * 1000,
                    )
                    for index, text in enumerate(texts)
                ]
                enqueue_seconds = time.perf_counter() - started

                started = time.perf_counter()
                drained = {"claimed": 0, "done": 0, "errors": 0, "duplicates": 0}
                worker = LexiconWorker(queued_service, batch_size=args.batch)
                while True:
                    summary = worker.run_once()
                    if summary["claimed"] == 0:
                        break
                    drained["claimed"] += summary["claimed"]
                    drained["done"] += summary["done"]
                    drained["errors"] += summary["errors"]
                    drained["duplicates"] += summary["duplicates"]
                worker_seconds = time.perf_counter() - started
                status = queued_service.queue_status()
                return {
                    "terms": args.terms,
                    "observations": args.observations,
                    "batch": args.batch,
                    "embedding": {
                        "provider": queued_service.models.spec.provider,
                        "model": queued_service.models.spec.model,
                        "dim": queued_service.models.spec.dim,
                    },
                    "direct": {
                        "seconds": round(direct_seconds, 3),
                        "per_item_ms": round(
                            1000 * direct_seconds / max(args.observations, 1), 3
                        ),
                    },
                    "enqueue": {
                        "seconds": round(enqueue_seconds, 3),
                        "per_item_ms": round(
                            1000 * enqueue_seconds / max(args.observations, 1), 3
                        ),
                        "receipts": len(receipts),
                    },
                    "worker": {
                        "seconds": round(worker_seconds, 3),
                        "per_item_ms": round(
                            1000 * worker_seconds / max(args.observations, 1), 3
                        ),
                        **drained,
                    },
                    "queue_counts": status["counts"],
                    "database_bytes": queued_service.config.db_path.stat().st_size
                    if queued_service.config.db_path.exists()
                    else 0,
                    "machine": {
                        "python": platform.python_version(),
                        "platform": platform.platform(),
                        "processor": platform.processor(),
                    },
                }
            finally:
                direct.db.close()
                queued_service.db.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--terms", type=int, default=2000)
    parser.add_argument("--observations", type=int, default=2000)
    parser.add_argument("--batch", type=int, default=64)
    parser.add_argument("--dim", type=int, default=256)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(_run(args), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
