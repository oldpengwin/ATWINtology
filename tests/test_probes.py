"""Diagnostic probes for limits that are still real.

The remaining probe is deliberately expected to fail until the base process
batches its SQL work. It is visible with ``pytest -rxX`` and does not break the
build; a pass means the limit moved.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from atwintology.worker import LexiconWorker
from conftest import make_runtime


@pytest.mark.xfail(strict=False, reason="worker still commits one ingest per item")
def test_worker_commits_once_per_batch(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path)
    try:
        for index in range(8):
            runtime.service.enqueue_ingest(
                owner="alice",
                text=f"The lantern number {index} is bright.",
                observed_at=1_800_000_000_000 + index * 1000,
            )
        commits = {"n": 0}
        original = runtime.service.db.transaction

        @contextmanager
        def counted():
            commits["n"] += 1
            with original() as connection:
                yield connection

        monkeypatch.setattr(runtime.service.db, "transaction", counted)
        worker = LexiconWorker(runtime.service, batch_size=8)
        summary = worker.run_once()
        assert summary["claimed"] == 8
        assert commits["n"] <= 3
    finally:
        runtime.close()



