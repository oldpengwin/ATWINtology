"""Run the public-site browser smoke against a local static server.

Usage:
    python tests/ui/run_site_smoke.py

The script stubs the browser model so it checks the UI contract without a
model download. The model path itself is exercised separately by the site's
loading UI and grounding checks.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


def main() -> int:
    if shutil.which("node") is None:
        print("Node.js is required for the site smoke test.", file=sys.stderr)
        return 2
    handler = partial(QuietHandler, directory=str(SITE))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    script_dir = Path(__file__).resolve().parent
    env = os.environ.copy()
    env["SITE_URL"] = base
    env["UI_ARTIFACTS"] = str(script_dir / "artifacts")
    if not env.get("NODE_PATH") and (script_dir / "node_modules" / "playwright").exists():
        env["NODE_PATH"] = str(script_dir / "node_modules")
    try:
        result = subprocess.run(
            ["node", str(script_dir / "site_smoke.mjs")],
            cwd=script_dir,
            env=env,
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
