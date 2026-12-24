"""A stopped agent's state can be resumed by a fresh process without loss."""

from __future__ import annotations

import json

import pytest

from atwintology.errors import LanguageSyncRequired, PayloadTooLarge
from conftest import make_runtime
from test_api import request, serve


def test_a_new_process_resumes_the_exact_handoff_and_current_terms(tmp_path):
    first = make_runtime(tmp_path)
    try:
        first.service.define(owner="alice", term="dolphin", definition="an aquatic mammal")
        first.taxonomy.create_class("alice", "Animal")
        first.taxonomy.create_class("alice", "Mammal", parent="Animal")
        first.taxonomy.assign_term("alice", "dolphin", "Mammal")
        state = {
            "task": "classify the remaining sea words",
            "done": ["dolphin"],
            "next": ["whale", "seal"],
            "open_questions": ["is seal a mammal?"],
        }
        created = first.service.create_handoff(
            owner="alice", state=state, note="ready for the next agent"
        )
    finally:
        first.close()

    second = make_runtime(tmp_path)
    try:
        packet = second.retrieval.resume("alice")
        assert packet["handoff_present"] is True
        handoff = packet["handoff"]
        assert handoff["handoff_id"] == created["handoff_id"]
        assert handoff["state"] == state
        assert handoff["state_digest"] == created["state_digest"]
        assert handoff["cursor_seq"] == created["cursor_seq"]
        assert packet["language"]["since"] == created["cursor_seq"]
        assert packet["language"]["cursor"] == created["cursor_seq"]
        assert packet["terms"][0]["term"] == "dolphin"
        assert packet["terms"][0]["effective_definition"] == "an aquatic mammal"
        assert packet["terms"][0]["class_ids"]
        assert [item["path"] for item in packet["taxonomy"]] == [
            ["Animal"],
            ["Animal", "Mammal"],
        ]
    finally:
        second.close()


def test_handoff_state_is_stored_whole_or_refused_at_the_bound(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        with pytest.raises(PayloadTooLarge):
            runtime.service.create_handoff(
                owner="alice", state={"blob": "x" * 70_000}
            )
        assert runtime.service.latest_handoff(owner="alice") is None
        assert runtime.service.create_handoff(
            owner="alice", state={"note": "fits"}
        )["state_bytes"] <= 65_536
    finally:
        runtime.close()


def test_a_tampered_handoff_is_refused_not_silently_returned(tmp_path):
    from atwintology.errors import StorageError

    runtime = make_runtime(tmp_path)
    try:
        runtime.service.create_handoff(owner="alice", state={"task": "original"})
        with runtime.service.db.transaction():
            runtime.service.db.connection().execute(
                "UPDATE handoffs SET state = ? WHERE owner_id = 'alice'",
                ('{"task":"tampered"}',),
            )
        with pytest.raises(StorageError):
            runtime.service.latest_handoff(owner="alice")
    finally:
        runtime.close()


def test_an_agent_handoff_obeys_the_sync_gate(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        runtime.service.define(owner="alice", term="signal", definition="a message")
        identity = runtime.service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="writer"
        )
        principal = runtime.service.authenticate(identity["token"])
        with pytest.raises(LanguageSyncRequired):
            runtime.service.create_handoff(
                owner="alice",
                state={"task": "blocked"},
                principal=principal,
                client_id="test-client",
            )
        updates = runtime.service.language_updates(
            owner="alice", principal=principal, client_id="test-client"
        )
        runtime.service.language_ack(
            owner="alice",
            cursor=updates["cursor"],
            principal=principal,
            client_id="test-client",
        )
        created = runtime.service.create_handoff(
            owner="alice",
            state={"task": "resumed"},
            principal=principal,
            client_id="test-client",
        )
        assert created["client_id"] == "test-client"
        event = runtime.service.language_updates(
            owner="alice",
            principal=principal,
            client_id="test-client",
            since=updates["cursor"],
        )["events"][-1]
        assert event["kind"] == "handoff.created"
        assert json.loads(json.dumps(created))["handoff_id"] == created["handoff_id"]
    finally:
        runtime.close()


def test_handoff_and_resume_http_endpoints_return_the_packet(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        runtime.service.define(owner="alice", term="whale", definition="a large mammal")
        with serve(runtime) as port:
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/handoff",
                body={
                    "owner": "alice",
                    "state": {"task": "carry on", "cursor_note": "read me"},
                },
            )
            assert status == 201, payload
            created = payload
            status, _, payload, _ = request(
                port, "GET", "/api/v1/resume?owner=alice"
            )
            assert status == 200, payload
            assert payload["handoff"]["handoff_id"] == created["handoff_id"]
            assert payload["handoff"]["state"]["task"] == "carry on"
            assert payload["terms"][0]["term"] == "whale"
    finally:
        runtime.close()
