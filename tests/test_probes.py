"""Diagnostic probes for limits that are still real.

These are deliberately expected to fail until the base process changes. They
are visible with ``pytest -rxX`` and do not break the build; a pass means the
limit moved.
"""

from __future__ import annotations

import pytest

from atwintology.worker import LexiconWorker
from conftest import FakeEmbedder, make_runtime


class CountingEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        return super().embed(texts)


@pytest.mark.xfail(strict=False, reason="worker still embeds one item per ingest")
def test_worker_batches_model_calls(tmp_path):
    embedder = CountingEmbedder()
    runtime = make_runtime(tmp_path, embedder=embedder)
    try:
        for index in range(8):
            runtime.service.enqueue_ingest(
                owner="alice",
                text=f"The lantern number {index} is bright.",
                observed_at=1_800_000_000_000 + index * 1000,
            )
        before = embedder.calls
        worker = LexiconWorker(runtime.service, batch_size=8)
        summary = worker.run_once()
        assert summary["claimed"] == 8
        assert embedder.calls - before <= 2
    finally:
        runtime.close()


@pytest.mark.xfail(strict=False, reason="thresholds are not calibrated per embedding space")
def test_thresholds_have_an_embedding_space_calibration_record(fake_runtime):
    status = fake_runtime.service.status()
    assert "calibration" in status
    assert status["calibration"]["embedding_provider"] == "fake"
