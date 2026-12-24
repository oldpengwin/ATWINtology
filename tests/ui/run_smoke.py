"""Run the browser smoke against a temporary, deterministic demo ledger.

Usage:
    python tests/ui/run_smoke.py

Requires Node.js and Playwright. Install the browser automation package with
``npm install`` in this directory (a system Chrome is used when available).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from atwintology.api import ApiServer  # noqa: E402
from atwintology.app import Runtime  # noqa: E402
from atwintology.config import load_config  # noqa: E402
from atwintology.demo import seed_demo  # noqa: E402
from atwintology.lexicon import LexiconService  # noqa: E402
from atwintology.retrieval import RetrievalService  # noqa: E402
from atwintology.semantics import SemanticService  # noqa: E402
from atwintology.translate import TranslationService  # noqa: E402


def main() -> int:
    if shutil.which("node") is None:
        print("Node.js is required for the browser smoke test.", file=sys.stderr)
        return 2
    home = Path(tempfile.mkdtemp(prefix="atwintology-ui-"))
    config = load_config(
        home=home,
        env={
            "ATWINTOLOGY_HOME": str(home),
            "ATWINTOLOGY_EMBED_PROVIDER": "hash",
            "ATWINTOLOGY_HASH_DIM": "64",
            "ATWINTOLOGY_LLM_PROVIDER": "none",
        },
    )
    service = LexiconService(config)
    retrieval = RetrievalService(service)
    runtime = Runtime(
        config,
        service,
        retrieval,
        TranslationService(service, retrieval),
        SemanticService(config, service.db),
    )
    try:
        seed_demo(runtime, owner="demo")
        server = ApiServer(runtime, ("127.0.0.1", 0))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        script_dir = Path(__file__).resolve().parent
        env = os.environ.copy()
        env["BASE_URL"] = base
        env["UI_ARTIFACTS"] = str(script_dir / "artifacts")
        if not env.get("NODE_PATH") and (script_dir / "node_modules" / "playwright").exists():
            env["NODE_PATH"] = str(script_dir / "node_modules")
        try:
            result = subprocess.run(
                ["node", str(script_dir / "smoke.mjs")],
                cwd=script_dir,
                env=env,
                check=False,
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
        return result.returncode
    finally:
        runtime.close()
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
