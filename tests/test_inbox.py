from __future__ import annotations

import json
import time

import pytest

from atwintology.errors import ConflictError, ProviderUnavailable, ValidationError
from atwintology.worker import LexiconWorker


def test_enqueue_then_worker_creates_one_observation(runtime):
    service = runtime.service
    queued = service.enqueue_ingest(
        owner="alice",
        text="The rigorous review is useful.",
        definitions=[{"term": "rigorous", "definition": "thorough"}],
    )
    assert queued["status"] == "pending"
    assert queued["lexicon_id"] == "human:alice"
    status = service.queue_status()
    assert status["counts"]["pending"] == 1
    assert status["oldest_pending_at"] is not None
    worker = LexiconWorker(service)
    summary = worker.run_once()
    assert summary == {
        "claimed": 1,
        "done": 1,
        "errors": 0,
        "duplicates": 0,
        "retries": 0,
        "lost": 0,
    }
    detail = runtime.retrieval.detail("alice", term="rigorous")
    assert detail["senses"][0]["definition"] == "thorough"
    row = service.db.connection().execute(
        "SELECT inbox_id FROM observations WHERE inbox_id = ?", (queued["id"],)
    ).fetchone()
    assert row is not None
    status = service.queue_status()
    assert status["counts"]["done"] == 1
    assert status["counts"]["pending"] == 0
    assert worker.run_once()["claimed"] == 0


def test_request_key_replays_the_same_receipt(runtime):
    service = runtime.service
    first = service.enqueue_ingest(
        owner="alice",
        text="The rubric is a shared test.",
        request_key="turn-0001",
    )
    second = service.enqueue_ingest(
        owner="alice",
        text="The rubric is a shared test.",
        request_key="turn-0001",
    )
    assert second["id"] == first["id"]
    assert second["deduplicated"] is True
    with pytest.raises(ConflictError):
        service.enqueue_ingest(
            owner="alice",
            text="The rubric is a different payload.",
            request_key="turn-0001",
        )
    assert service.queue_status()["counts"]["pending"] == 1
    other_owner = service.enqueue_ingest(
        owner="bob",
        text="The rubric is a different owner's word.",
        request_key="turn-0001",
    )
    assert other_owner["id"] != first["id"]


def test_worker_preserves_the_agent_lane_and_rechecks_revocation(runtime, monkeypatch):
    service = runtime.service
    credential = service.create_credential(
        "alice", kind="agent", model="atlas-4b", label="worker test"
    )
    principal = service.authenticate(credential["token"])
    queued = service.enqueue_ingest(
        owner="alice",
        text="The agent observes the trace.",
        author_kind="agent",
        model="atlas-4b",
        principal=principal,
    )
    worker = LexiconWorker(service)
    assert worker.run_once()["done"] == 1
    row = service.db.connection().execute(
        "SELECT lexicon_id FROM observations WHERE inbox_id = ?", (queued["id"],)
    ).fetchone()
    assert row["lexicon_id"] == "agent:alice:atlas-4b"

    service.revoke_credential(credential["id"])
    revoked = service.enqueue_ingest(
        owner="alice",
        text="The agent tries again after revocation.",
        author_kind="agent",
        model="atlas-4b",
        principal=principal,
    )
    calls = []
    original_embed = service.models.embed

    def spy(texts, *, kind="context"):
        calls.append(list(texts))
        return original_embed(texts, kind=kind)

    monkeypatch.setattr(service.models, "embed", spy)
    summary = worker.run_once()
    assert not any(
        "tries again after revocation" in text
        for batch in calls
        for text in batch
    )
    assert summary["errors"] == 1
    row = service.db.connection().execute(
        "SELECT status, error FROM inbox WHERE id = ?", (revoked["id"],)
    ).fetchone()
    assert row["status"] == "error"
    assert "revoked" in str(row["error"]).lower()
    assert service.queue_status()["counts"]["error"] == 1
    assert worker.requeue_errors() == 1
    assert worker.run_once()["errors"] == 1


def test_revocation_during_ingest_embedding_blocks_the_write(runtime, monkeypatch):
    service = runtime.service
    credential = service.create_credential(
        "alice", kind="agent", model="atlas-4b", label="race test"
    )
    principal = service.authenticate(credential["token"])
    queued = service.enqueue_ingest(
        owner="alice",
        text="The agent observes the trace.",
        author_kind="agent",
        model="atlas-4b",
        principal=principal,
    )
    worker = LexiconWorker(service)
    monkeypatch.setattr(worker, "_prewarm", lambda rows: None)
    original_embed = service.models.embed
    revoked = {"done": False}

    def embed_and_revoke(texts, *, kind="context"):
        if not revoked["done"]:
            revoked["done"] = True
            service.revoke_credential(credential["id"])
        return original_embed(texts, kind=kind)

    monkeypatch.setattr(service.models, "embed", embed_and_revoke)
    summary = worker.run_once()
    assert summary["errors"] == 1
    assert service.db.connection().execute(
        "SELECT COUNT(*) FROM observations WHERE inbox_id = ?", (queued["id"],)
    ).fetchone()[0] == 0
    row = service.db.connection().execute(
        "SELECT status, error FROM inbox WHERE id = ?", (queued["id"],)
    ).fetchone()
    assert row["status"] == "error"
    assert "credential" in str(row["error"]).lower()
    revoked = service.db.connection().execute(
        "SELECT revoked_at FROM credentials WHERE id = ?", (credential["id"],)
    ).fetchone()
    assert revoked["revoked_at"] is not None
    assert service.authenticate(credential["token"]) is None


def test_transient_failure_retries_with_backoff_then_succeeds(runtime, monkeypatch):
    service = runtime.service
    queued = service.enqueue_ingest(owner="alice", text="The lantern is bright.")
    worker = LexiconWorker(service)
    original = service.ingest
    calls = {"n": 0}

    def flaky(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ProviderUnavailable("The local model is temporarily unavailable")
        return original(**kwargs)

    monkeypatch.setattr(service, "ingest", flaky)
    summary = worker.run_once()
    assert summary["retries"] == 1
    assert summary["errors"] == 0
    row = service.db.connection().execute(
        "SELECT status, attempts, available_at, error FROM inbox WHERE id = ?",
        (queued["id"],),
    ).fetchone()
    assert row["status"] == "pending"
    assert row["attempts"] == 1
    assert row["available_at"] > 0
    assert "temporarily unavailable" in str(row["error"]).lower()
    assert worker.run_once()["claimed"] == 0
    with service.db.transaction():
        service.db.connection().execute(
            "UPDATE inbox SET available_at = 0 WHERE id = ?", (queued["id"],)
        )
    summary = worker.run_once()
    assert summary["done"] == 1
    assert calls["n"] == 2
    row = service.db.connection().execute(
        "SELECT status, attempts FROM inbox WHERE id = ?", (queued["id"],)
    ).fetchone()
    assert row["status"] == "done"
    assert row["attempts"] == 2


def test_transient_failure_becomes_terminal_after_max_attempts(runtime, monkeypatch):
    service = runtime.service
    queued = service.enqueue_ingest(owner="alice", text="The lantern is bright.")
    worker = LexiconWorker(service)
    monkeypatch.setattr(
        service,
        "ingest",
        lambda **kwargs: (_ for _ in ()).throw(
            ProviderUnavailable("The local model is temporarily unavailable")
        ),
    )
    for attempt in range(5):
        if attempt:
            with service.db.transaction():
                service.db.connection().execute(
                    "UPDATE inbox SET available_at = 0 WHERE id = ?", (queued["id"],)
                )
        worker.run_once()
    row = service.db.connection().execute(
        "SELECT status, attempts FROM inbox WHERE id = ?", (queued["id"],)
    ).fetchone()
    assert row["status"] == "error"
    assert row["attempts"] == 5


def test_worker_lease_token_does_not_overwrite_a_finished_row(runtime):
    service = runtime.service
    queued = service.enqueue_ingest(owner="alice", text="The lantern is bright.")
    worker = LexiconWorker(service)
    rows, token = worker._claim()
    assert len(rows) == 1
    with service.db.transaction():
        service.db.connection().execute(
            "UPDATE inbox SET status = 'done', lease_token = 'other' WHERE id = ?",
            (queued["id"],),
        )
    assert worker._finish(queued["id"], token) is False
    row = service.db.connection().execute(
        "SELECT status, lease_token FROM inbox WHERE id = ?", (queued["id"],)
    ).fetchone()
    assert row["status"] == "done"
    assert row["lease_token"] == "other"


def test_crash_after_ingest_replays_without_a_second_observation(runtime):
    service = runtime.service
    queued = service.enqueue_ingest(owner="alice", text="The lantern is bright.")
    payload = json.loads(
        service.db.connection().execute(
            "SELECT payload FROM inbox WHERE id = ?", (queued["id"],)
        ).fetchone()["payload"]
    )
    payload.pop("principal", None)
    service.ingest(**payload, inbox_id=queued["id"])
    assert service.db.connection().execute(
        "SELECT COUNT(*) FROM observations WHERE inbox_id = ?", (queued["id"],)
    ).fetchone()[0] == 1
    summary = LexiconWorker(service).run_once()
    assert summary["done"] == 1
    assert summary["duplicates"] == 1
    assert service.db.connection().execute(
        "SELECT COUNT(*) FROM observations WHERE inbox_id = ?", (queued["id"],)
    ).fetchone()[0] == 1


def test_stale_processing_claim_is_recovered(runtime):
    service = runtime.service
    queued = service.enqueue_ingest(owner="alice", text="The lantern is bright.")
    now = int(time.time() * 1000)
    with service.db.transaction():
        service.db.connection().execute(
            "UPDATE inbox SET status = 'processing', started_at = ?, "
            "attempts = attempts + 1 WHERE id = ?",
            (now - 3_600_000, queued["id"]),
        )
    worker = LexiconWorker(service, lease_seconds=30)
    assert worker.run_once()["claimed"] == 1
    assert worker.run_once()["claimed"] == 0
    row = service.db.connection().execute(
        "SELECT status, attempts FROM inbox WHERE id = ?", (queued["id"],)
    ).fetchone()
    assert row["status"] == "done"
    assert row["attempts"] == 2


def test_invalid_payload_goes_to_error_and_can_be_requeued(runtime):
    service = runtime.service
    with service.db.transaction():
        service.db.connection().execute(
            "INSERT INTO inbox (id, owner_id, lexicon_id, payload, created_at) "
            "VALUES ('inb_broken', 'alice', 'human:alice', "
            "'{\"owner\":\"Bad Owner\",\"text\":\"broken\"}', 1)"
        )
    worker = LexiconWorker(service)
    assert worker.run_once()["errors"] == 1
    row = service.db.connection().execute(
        "SELECT status, error FROM inbox WHERE id = 'inb_broken'"
    ).fetchone()
    assert row["status"] == "error"
    assert "invalid_request" in str(row["error"])
    assert worker.requeue_errors() == 1
    row = service.db.connection().execute(
        "SELECT status, error FROM inbox WHERE id = 'inb_broken'"
    ).fetchone()
    assert row["status"] == "pending"
    assert row["error"] is None


def test_enqueue_preflight_refuses_invalid_requests(runtime):
    service = runtime.service
    with pytest.raises(ValidationError):
        service.enqueue_ingest(owner="Bad Owner", text="hello")
    with pytest.raises(ValidationError):
        service.enqueue_ingest(owner="alice", text="")
    with pytest.raises(ValidationError):
        service.enqueue_ingest(
            owner="alice",
            text="hello",
            definitions=[{"term": "x", "definition": "y"}],
        )
    assert service.queue_status()["total"] == 0
