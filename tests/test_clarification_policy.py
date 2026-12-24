"""Current-mode clarifications neither pile up nor wait forever for an agent."""

from __future__ import annotations

import pytest

from atwintology.errors import ForbiddenError, LanguageSyncRequired
from conftest import FakeChat, FakeEmbedder, make_runtime

BASE = 1_700_000_000_000


def _definitions(service):
    return [
        {"term": "roaming", "definition": "walking around without a route"},
        {"term": "wandering", "definition": "walking around without a route or aim"},
    ]


def test_stale_clarifications_auto_expire_in_current_mode(tmp_path):
    now = [BASE]
    runtime = make_runtime(
        tmp_path,
        embedder=FakeEmbedder(),
        chat=FakeChat(),
        clock=lambda: now[0],
        extra_env={"ATWINTOLOGY_CLARIFY_AUTO_EXPIRE_DAYS": "14"},
    )
    try:
        runtime.service.ingest(
            owner="alice",
            text="Roaming and wandering are both walking around.",
            definitions=_definitions(runtime.service),
        )
        assert len(runtime.service.list_clarifications("alice", status="open")) == 1
        now[0] += 15 * 86_400_000
        assert runtime.service.list_clarifications("alice", status="open") == []
        dismissed = runtime.service.list_clarifications("alice", status="dismissed")
        assert dismissed and "Auto-expired" in dismissed[0]["note"]
    finally:
        runtime.close()


def test_an_agent_can_resolve_a_high_similarity_clarification_in_current_mode(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        runtime.service.ingest(
            owner="alice",
            text="Roaming and wandering are both walking around.",
            definitions=_definitions(runtime.service),
        )
        item = runtime.service.list_clarifications("alice", status="open")[0]
        assert item["similarity"] >= runtime.config.clarify_agent_min
        identity = runtime.service.create_credential(
            "alice", kind="agent", model="atlas-a", label="resolver"
        )
        principal = runtime.service.authenticate(identity["token"])
        with pytest.raises(LanguageSyncRequired):
            runtime.service.answer_clarification(
                item["id"],
                resolution="same",
                principal=principal,
                client_id="clarifier",
            )
        updates = runtime.service.language_updates(
            owner="alice", principal=principal, client_id="clarifier"
        )
        runtime.service.language_ack(
            owner="alice",
            cursor=updates["cursor"],
            principal=principal,
            client_id="clarifier",
        )
        result = runtime.service.answer_clarification(
            item["id"],
            resolution="same",
            note="same by high similarity",
            principal=principal,
            client_id="clarifier",
        )
        assert result["status"] == "resolved"
        relation = runtime.service.db.connection().execute(
            "SELECT kind FROM sense_relations"
        ).fetchone()
        assert relation["kind"] == "equivalent"
    finally:
        runtime.close()


def test_agent_clarification_resolution_is_refused_in_steward_mode(tmp_path):
    runtime = make_runtime(
        tmp_path,
        embedder=FakeEmbedder(),
        chat=FakeChat(),
        governance="steward",
    )
    try:
        runtime.service.ingest(
            owner="alice",
            text="Roaming and wandering are both walking around.",
            definitions=_definitions(runtime.service),
        )
        item = runtime.service.list_clarifications("alice", status="open")[0]
        identity = runtime.service.create_credential(
            "alice", kind="agent", model="atlas-a", label="resolver"
        )
        principal = runtime.service.authenticate(identity["token"])
        updates = runtime.service.language_updates(
            owner="alice", principal=principal, client_id="steward-test"
        )
        runtime.service.language_ack(
            owner="alice",
            cursor=updates["cursor"],
            principal=principal,
            client_id="steward-test",
        )
        with pytest.raises(ForbiddenError):
            runtime.service.answer_clarification(
                item["id"],
                resolution="same",
                principal=principal,
                client_id="steward-test",
            )
    finally:
        runtime.close()
