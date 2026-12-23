from __future__ import annotations

import time

import pytest

from atwintology.errors import ConflictError, ValidationError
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
    assert summary == {"claimed": 1, "done": 1, "errors": 0, "duplicates": 0}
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


def test_worker_preserves_the_agent_lane_and_rechecks_revocation(runtime):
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
    summary = worker.run_once()
    assert summary["errors"] == 1
    row = service.db.connection().execute(
        "SELECT status, error FROM inbox WHERE id = ?", (revoked["id"],)
    ).fetchone()
    assert row["status"] == "error"
    assert "revoked" in str(row["error"]).lower()
    assert service.queue_status()["counts"]["error"] == 1
    assert worker.requeue_errors() == 1
    assert worker.run_once()["errors"] == 1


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
