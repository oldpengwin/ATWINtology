from __future__ import annotations

import pytest

from atwintology.errors import ForbiddenError, LanguageSyncRequired, ValidationError
from conftest import FakeChat, FakeEmbedder, make_runtime


def _agent(service, owner, model, label="test"):
    identity = service.create_credential(owner, kind="agent", model=model, label=label)
    return identity, service.authenticate(identity["token"])


def test_agents_see_each_others_language_and_can_reply_with_a_typed_act(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        _a, alice_agent = _agent(service, "alice", "atlas-4b", "A")
        _b, bob_agent = _agent(service, "alice", "other-4b", "B")
        service.define(
            owner="alice",
            scope="agent",
            model="atlas-4b",
            term="tunnel",
            definition="a private channel between two agents",
            principal=alice_agent,
        )
        updates = service.language_updates(
            owner="alice", principal=bob_agent, since=0, client_id="b-1"
        )
        changed = [
            event
            for event in updates["events"]
            if event["kind"] == "sense.created"
            and event["payload"].get("term") == "tunnel"
        ]
        assert changed
        assert updates["latest_cursor"] >= updates["cursor"]
        service.language_ack(
            owner="alice",
            principal=bob_agent,
            client_id="b-1",
            cursor=updates["cursor"],
        )
        act = service.language_act(
            owner="alice",
            principal=bob_agent,
            client_id="b-1",
            term="tunnel",
            act="challenge",
            text="Which tunnel do you mean?",
            to={"model": "atlas-4b"},
            request_key="b-1-act-1",
        )
        assert act["id"].startswith("lact_")
        seen = service.language_updates(
            owner="alice", principal=alice_agent, client_id="a-1"
        )
        replies = [
            event
            for event in seen["events"]
            if event["kind"] == "act.challenge"
            and event["payload"].get("act_id") == act["id"]
        ]
        assert replies
        assert replies[0]["payload"]["to"]["model"] == "atlas-4b"
    finally:
        runtime.close()


def test_cursor_is_per_agent_client_and_survives_a_restart(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        identity, agent = _agent(service, "alice", "atlas-4b")
        service.define(owner="alice", term="rubric", definition="a scoring guide")
        first = service.language_updates(
            owner="alice", principal=agent, client_id="session-one"
        )
        cursor = first["latest_cursor"]
        service.language_ack(
            owner="alice", principal=agent, client_id="session-one", cursor=cursor
        )
        other = service.language_updates(
            owner="alice", principal=agent, client_id="session-two"
        )
        assert other["since"] == 0
        assert other["cursor"] == first["cursor"]
    finally:
        runtime.close()
    restarted = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = restarted.service
        agent = service.authenticate(identity["token"])
        again = service.language_updates(
            owner="alice", principal=agent, client_id="session-one"
        )
        assert again["since"] == cursor
        assert again["resync_required"] is False
    finally:
        restarted.close()


def test_agent_language_is_owner_scoped(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        _b, bob_agent = _agent(service, "bob", "atlas-4b")
        with pytest.raises(ForbiddenError):
            service.language_updates(owner="alice", principal=bob_agent)
        with pytest.raises(ForbiddenError):
            service.language_act(
                owner="alice",
                principal=bob_agent,
                term="anything",
                act="confirm",
            )
    finally:
        runtime.close()


def test_act_retry_is_idempotent_and_inputs_are_bounded(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        _a, agent = _agent(service, "alice", "atlas-4b")
        service.define(owner="alice", term="tunnel", definition="a private channel")
        initial = service.language_updates(owner="alice", principal=agent, client_id="a-1")
        service.language_ack(
            owner="alice",
            principal=agent,
            client_id="a-1",
            cursor=initial["latest_cursor"],
        )
        first = service.language_act(
            owner="alice",
            principal=agent,
            client_id="a-1",
            term="tunnel",
            act="challenge",
            text="Why?",
            request_key="same-request",
        )
        second = service.language_act(
            owner="alice",
            principal=agent,
            client_id="a-1",
            term="tunnel",
            act="confirm",
            text="Different payload on the same key",
            request_key="same-request",
        )
        assert first["id"] == second["id"]
        assert second["deduplicated"] is True
        with pytest.raises(ValidationError):
            service.language_act(
                owner="alice",
                principal=agent,
                client_id="a-1",
                term="tunnel",
                act="challenge",
                text="x" * 501,
            )
        with pytest.raises(ValidationError):
            service.language_act(
                owner="alice",
                principal=agent,
                client_id="a-1",
                term="tunnel",
                act="shout",
            )
    finally:
        runtime.close()


def test_pruned_language_events_force_an_agent_resync(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        _a, agent = _agent(service, "alice", "atlas-4b")
        service.define(owner="alice", term="tunnel", definition="a private channel")
        before = service.language_updates(
            owner="alice", principal=agent, since=0, client_id="a-1"
        )
        service.language_prune(owner="alice", keep=0)
        after = service.language_updates(
            owner="alice", principal=agent, since=0, client_id="a-1"
        )
        assert before["latest_cursor"] > 0
        assert after["resync_required"] is True
    finally:
        runtime.close()


def test_strict_sync_gate_requires_acknowledged_cursor(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        _a, agent = _agent(service, "alice", "atlas-4b")
        service.define(owner="alice", term="shared", definition="a shared word")
        with pytest.raises(LanguageSyncRequired) as failure:
            service.require_agent_sync(owner="alice", principal=agent, client_id="a-1")
        assert failure.value.public()["latest_cursor"] > 0
        updates = service.language_updates(
            owner="alice", principal=agent, client_id="a-1"
        )
        service.language_ack(
            owner="alice",
            principal=agent,
            client_id="a-1",
            cursor=updates["latest_cursor"],
        )
        service.require_agent_sync(owner="alice", principal=agent, client_id="a-1")
    finally:
        runtime.close()
