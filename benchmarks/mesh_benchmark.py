"""Measure the local language feed, cursor sync, act, and prune on a synthetic ledger.

The default hash embedder makes the numbers about the mesh path itself. The
feed page, strict gate, and act are timed after 2,000 definitions so the log is
not empty.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
import time
from pathlib import Path
from typing import Any

from atwintology.config import load_config
from atwintology.lexicon import LexiconService


def _run(args: argparse.Namespace) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="atwintology-mesh-") as directory:
        home = Path(directory)
        config = load_config(
            home=home,
            env={
                "ATWINTOLOGY_HOME": str(home),
                "ATWINTOLOGY_EMBED_PROVIDER": "hash",
                "ATWINTOLOGY_EMBED_MODEL": f"hash-{args.dim}",
                "ATWINTOLOGY_LLM_PROVIDER": "none",
                "ATWINTOLOGY_HASH_DIM": str(args.dim),
                "ATWINTOLOGY_CLARIFY_MIN": "1.0",
            },
        )
        service = LexiconService(config)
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
                )
            define_seconds = time.perf_counter() - started
            identity = service.create_credential(
                "bench", kind="agent", model="bench-agent", label="mesh benchmark"
            )
            agent = service.authenticate(identity["token"])

            started = time.perf_counter()
            first = service.language_updates(
                owner="bench",
                principal=agent,
                client_id="bench-client",
                since=0,
                limit=args.page,
            )
            first_page_seconds = time.perf_counter() - started
            latest = first["latest_cursor"]
            tail_since = max(0, latest - args.page)
            started = time.perf_counter()
            service.language_updates(
                owner="bench",
                principal=agent,
                client_id="bench-client",
                since=tail_since,
                limit=args.page,
            )
            tail_page_seconds = time.perf_counter() - started
            service.language_ack(
                owner="bench",
                principal=agent,
                client_id="bench-client",
                cursor=latest,
            )
            started = time.perf_counter()
            service.require_agent_sync(
                owner="bench", principal=agent, client_id="bench-client"
            )
            strict_seconds = time.perf_counter() - started
            started = time.perf_counter()
            act = service.language_act(
                owner="bench",
                principal=agent,
                client_id="bench-client",
                term="term0",
                act="propose",
                text="benchmark act",
                to={"model": "bench-agent"},
                request_key="benchmark-act",
            )
            act_seconds = time.perf_counter() - started
            started = time.perf_counter()
            service.language_prune(owner="bench", keep=args.keep)
            prune_seconds = time.perf_counter() - started
            after = service.language_updates(
                owner="bench",
                principal=agent,
                client_id="bench-client",
                since=0,
                limit=args.page,
            )
            database_bytes = config.db_path.stat().st_size if config.db_path.exists() else 0
            rss_mb = None
            try:
                import psutil

                rss_mb = round(psutil.Process().memory_info().rss / 1024 / 1024, 1)
            except Exception:  # optional measurement only
                pass
            return {
                "terms": args.terms,
                "page": args.page,
                "keep": args.keep,
                "seconds": {
                    "define": round(define_seconds, 3),
                    "feed_first_page": round(first_page_seconds, 3),
                    "feed_tail_page": round(tail_page_seconds, 3),
                    "strict_check": round(strict_seconds, 6),
                    "act": round(act_seconds, 6),
                    "prune": round(prune_seconds, 3),
                },
                "feed": {
                    "latest_cursor": latest,
                    "first_page_events": len(first["events"]),
                    "first_page_has_more": first["has_more"],
                    "act_event_seq": act["event_seq"],
                    "after_prune_latest": after["latest_cursor"],
                    "after_prune_resync": after["resync_required"],
                    "after_prune_min": after["min_cursor"],
                },
                "checks": {
                    "events": int(
                        service.db.connection()
                        .execute("SELECT COUNT(*) AS n FROM language_events")
                        .fetchone()["n"]
                    ),
                    "acts": int(
                        service.db.connection()
                        .execute("SELECT COUNT(*) AS n FROM language_acts")
                        .fetchone()["n"]
                    ),
                    "cursors": int(
                        service.db.connection()
                        .execute("SELECT COUNT(*) AS n FROM agent_cursors")
                        .fetchone()["n"]
                    ),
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
    parser.add_argument("--page", type=int, default=100)
    parser.add_argument("--keep", type=int, default=1000)
    parser.add_argument("--dim", type=int, default=256)
    args = parser.parse_args()
    print(json.dumps(_run(args), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
