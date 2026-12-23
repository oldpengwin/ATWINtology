"""Crash-recovery coverage for the durable inbox worker.

These tests use the real SQLite database and the worker's real claim, fence,
retry, and requeue paths. The clock is injected into the worker module so a
lease can expire without sleeping.
"""

from __future__ import annotations

import json
import time

import pytest

from atwintology import worker as worker_module
from atwintology.errors import ProviderUnavailable
from atwintology.worker import MAX_WORKER_ATTEMPTS, LexiconWorker


class FakeClock:
    def __init__(self, start_ms: int) -> None:
        self.now = start_ms

    def __call__(self) -> int:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += int(seconds * 1000)


def _inbox_row(service, inbox_id):
    return service.db.connection().execute(
        "SELECT status, attempts, started_at, finished_at, lease_token, payload, error "
        "FROM inbox WHERE id = ?",
        (inbox_id,),
    ).fetchone()


def _observations(service, inbox_id) -> int:
    return int(
        service.db.connection().execute(
            "SELECT COUNT(*) FROM observations WHERE inbox_id = ?", (inbox_id,)
        ).fetchone()[0]
    )


def _observation_total(service) -> int:
    return int(
        service.db.connection().execute(
            "SELECT COUNT(*) FROM observations"
        ).fetchone()[0]
    )


def _status_counts(service) -> dict[str, int]:
    rows = service.db.connection().execute(
        "SELECT status, COUNT(*) AS n FROM inbox GROUP BY status"
    ).fetchall()
    return {str(row["status"]): int(row["n"]) for row in rows}


def _worker_clock(monkeypatch) -> FakeClock:
    # Enqueue uses the service clock; the worker's injected clock starts ahead
    # of it so a freshly created row is immediately eligible.
    clock = FakeClock(int(time.time() * 1000) + 5_000)
    monkeypatch.setattr(worker_module, "now_ms", clock)
    return clock


def test_crashed_lease_is_recovered_after_expiry(runtime, monkeypatch):
    service = runtime.service
    queued = service.enqueue_ingest(owner="alice", text="The lantern is bright.")
    clock = _worker_clock(monkeypatch)
    lease_seconds = 30

    class CrashBeforeAck(LexiconWorker):
        def _prewarm(self, rows):
            raise RuntimeError("simulated worker death before ack")

    crashed = CrashBeforeAck(service, lease_seconds=lease_seconds)
    with pytest.raises(RuntimeError, match="simulated worker death"):
        crashed.run_once()

    row = _inbox_row(service, queued["id"])
    assert row["status"] == "processing"
    assert row["attempts"] == 1
    assert row["lease_token"]
    assert row["finished_at"] is None
    assert _observations(service, queued["id"]) == 0

    # Nobody may take the lease while it is still live.
    clock.advance(lease_seconds - 1)
    assert LexiconWorker(service, lease_seconds=lease_seconds).run_once()["claimed"] == 0
    assert _inbox_row(service, queued["id"])["status"] == "processing"

    # After expiry the row is returned to pending, leased again, and finished.
    clock.advance(2)
    summary = LexiconWorker(service, lease_seconds=lease_seconds).run_once()
    assert summary["claimed"] == 1
    assert summary["done"] == 1
    row = _inbox_row(service, queued["id"])
    assert row["status"] == "done"
    assert row["attempts"] == 2
    assert row["lease_token"] is None
    assert row["finished_at"] is not None
    assert _observations(service, queued["id"]) == 1


def test_stale_lease_token_cannot_finish_or_fail_a_recovered_item(runtime, monkeypatch):
    service = runtime.service
    queued = service.enqueue_ingest(owner="alice", text="The lantern is bright.")
    clock = _worker_clock(monkeypatch)
    lease_seconds = 30

    stale_worker = LexiconWorker(service, lease_seconds=lease_seconds)
    stale_rows, stale_token = stale_worker._claim()
    assert len(stale_rows) == 1
    clock.advance(lease_seconds + 1)

    recovery_worker = LexiconWorker(service, lease_seconds=lease_seconds)
    recovered_rows, fresh_token = recovery_worker._claim()
    assert len(recovered_rows) == 1
    assert fresh_token != stale_token
    row = _inbox_row(service, queued["id"])
    assert row["status"] == "processing"
    assert row["attempts"] == 2
    assert row["lease_token"] == fresh_token
    claimed_at = row["started_at"]

    # A stale worker's completion, failure, and heartbeat must all be fenced by
    # the lease token; otherwise it overwrites the worker that recovered it.
    assert stale_worker._finish(queued["id"], stale_token) is False
    assert (
        stale_worker._fail(
            queued["id"],
            stale_token,
            1,
            ProviderUnavailable("The local model is temporarily unavailable"),
        )
        is False
    )
    clock.advance(1)
    stale_worker._heartbeat(stale_token)
    row = _inbox_row(service, queued["id"])
    assert row["status"] == "processing"
    assert row["attempts"] == 2
    assert row["lease_token"] == fresh_token
    assert row["started_at"] == claimed_at
    assert row["finished_at"] is None

    # The current lease holder completes the item for real.
    payload = json.loads(str(row["payload"]))
    principal = payload.pop("principal", None)
    service.ingest(**payload, inbox_id=queued["id"], principal=principal)
    assert recovery_worker._finish(queued["id"], fresh_token) is True
    row = _inbox_row(service, queued["id"])
    assert row["status"] == "done"
    assert row["attempts"] == 2
    assert row["lease_token"] is None
    assert _observations(service, queued["id"]) == 1

    # The stale worker cannot overwrite an item that has already completed.
    assert stale_worker._finish(queued["id"], stale_token) is False
    assert _inbox_row(service, queued["id"])["status"] == "done"
    assert _observations(service, queued["id"]) == 1


def test_lease_loss_is_bounded_by_max_attempts(runtime, monkeypatch):
    service = runtime.service
    queued = service.enqueue_ingest(owner="alice", text="The lantern is bright.")
    clock = _worker_clock(monkeypatch)
    lease_seconds = 30
    worker = LexiconWorker(service, lease_seconds=lease_seconds)

    for attempt in range(1, MAX_WORKER_ATTEMPTS + 1):
        rows, token = worker._claim()
        assert len(rows) == 1
        assert token
        assert _inbox_row(service, queued["id"])["attempts"] == attempt
        clock.advance(lease_seconds + 1)

    # The next claim refuses to hand out an item that has lost its lease too
    # many times, rather than ping-ponging it forever.
    summary = worker.run_once()
    assert summary["claimed"] == 0
    row = _inbox_row(service, queued["id"])
    assert row["status"] == "error"
    assert row["attempts"] == MAX_WORKER_ATTEMPTS
    assert row["lease_token"] is None
    assert row["finished_at"] is not None
    assert json.loads(str(row["error"]))["code"] == "lease_exhausted"
    assert _observations(service, queued["id"]) == 0


def test_requeue_errors_is_bounded_and_restores_the_attempt_budget(runtime, monkeypatch):
    service = runtime.service
    queued = [
        service.enqueue_ingest(owner="alice", text=f"The lantern number {index} is bright.")
        for index in range(3)
    ]
    clock = _worker_clock(monkeypatch)
    worker = LexiconWorker(service, lease_seconds=30)
    original = service.ingest
    failing = {"on": True}

    def flaky(**kwargs):
        if failing["on"]:
            raise ProviderUnavailable("The local model is temporarily unavailable")
        return original(**kwargs)

    monkeypatch.setattr(service, "ingest", flaky)
    for _ in range(MAX_WORKER_ATTEMPTS):
        assert worker.run_once()["claimed"] == 3
        clock.advance(10)

    rows = [
        _inbox_row(service, queued[index]["id"]) for index in range(len(queued))
    ]
    assert {row["status"] for row in rows} == {"error"}
    assert {row["attempts"] for row in rows} == {MAX_WORKER_ATTEMPTS}

    # The limit selects a subset; requeued rows get a fresh attempt budget.
    assert worker.requeue_errors(limit=2) == 2
    rows = [
        _inbox_row(service, queued[index]["id"]) for index in range(len(queued))
    ]
    pending = [row for row in rows if row["status"] == "pending"]
    errored = [row for row in rows if row["status"] == "error"]
    assert len(pending) == 2
    assert len(errored) == 1
    for row in pending:
        assert row["attempts"] == 0
        assert row["error"] is None
        assert row["lease_token"] is None

    failing["on"] = False
    summary = worker.run_once()
    assert summary["claimed"] == 2
    assert summary["done"] == 2
    assert _status_counts(service) == {"done": 2, "error": 1}

    assert worker.requeue_errors() == 1
    assert worker.run_once()["done"] == 1
    assert _status_counts(service) == {"done": 3}
    assert _observation_total(service) == 3
    for item in queued:
        assert _observations(service, item["id"]) == 1


def test_crash_at_batch_chunk_boundary_leaves_no_duplicate_or_lost_item(
    runtime, monkeypatch
):
    service = runtime.service
    items = [
        service.enqueue_ingest(
            owner="alice", text=f"The lantern number {index} is bright."
        )
        for index in range(65)
    ]
    clock = _worker_clock(monkeypatch)
    lease_seconds = 30
    worker = LexiconWorker(service, batch_size=65, lease_seconds=lease_seconds)
    original_prewarm = worker._prewarm
    calls = {"n": 0}

    def crash_on_second_chunk(rows):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated crash at the batch chunk boundary")
        return original_prewarm(rows)

    monkeypatch.setattr(worker, "_prewarm", crash_on_second_chunk)
    with pytest.raises(RuntimeError, match="simulated crash at the batch chunk boundary"):
        worker.run_once()

    assert calls["n"] == 2
    # The 64-item chunk committed; the 65th item is still leased, not lost.
    assert _status_counts(service) == {"done": 64, "processing": 1}
    assert _observation_total(service) == 64
    leftover = service.db.connection().execute(
        "SELECT id, attempts, lease_token FROM inbox WHERE status = 'processing'"
    ).fetchone()
    assert leftover is not None
    assert leftover["attempts"] == 1
    assert leftover["lease_token"]

    clock.advance(lease_seconds - 1)
    assert (
        LexiconWorker(
            service, batch_size=65, lease_seconds=lease_seconds
        ).run_once()["claimed"]
        == 0
    )
    clock.advance(2)
    summary = LexiconWorker(
        service, batch_size=65, lease_seconds=lease_seconds
    ).run_once()
    assert summary["claimed"] == 1
    assert summary["done"] == 1

    assert _status_counts(service) == {"done": 65}
    assert _observation_total(service) == 65
    duplicates = service.db.connection().execute(
        "SELECT inbox_id, COUNT(*) AS n FROM observations "
        "WHERE inbox_id IS NOT NULL GROUP BY inbox_id HAVING COUNT(*) > 1"
    ).fetchall()
    assert duplicates == []
    for item in items:
        assert _observations(service, item["id"]) == 1
    recovered = _inbox_row(service, leftover["id"])
    assert recovered["status"] == "done"
    assert recovered["attempts"] == 2
