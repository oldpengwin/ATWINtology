"""The standard MCP write path is gated by the same sync cursor as HTTP."""

from __future__ import annotations

import asyncio

import pytest

from atwintology.errors import LanguageSyncRequired
from atwintology.mcp.server import (
    AtwinMcpTools,
    McpSession,
    build_server,
)
from conftest import FakeChat, FakeEmbedder, make_runtime


def _agent(runtime):
    identity = runtime.service.create_credential(
        "alice", kind="agent", model="atlas-4b", label="mcp writer"
    )
    session = McpSession(
        runtime=runtime,
        owner="alice",
        scope="agent",
        model="atlas-4b",
        token=identity["token"],
        auth_required=False,
        write=True,
        client_id="claude-code",
    )
    return AtwinMcpTools(session), session


def test_write_server_exposes_the_gated_tools_and_instructions(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        tools, session = _agent(runtime)
        server = build_server(session)
        names = {tool.name for tool in asyncio.run(server.list_tools())}
        assert {
            "atwin_resume",
            "atwin_sync",
            "atwin_define",
            "atwin_ingest",
            "atwin_act",
            "atwin_handoff",
            "atwin_classify",
            "atwin_unclassify",
            "atwin_resolve",
        } <= names
        assert "read + write" in (server.title or "")
        instructions = server.instructions or ""
        assert "atwin_sync" in instructions
        assert "atwin_handoff" in instructions
        assert "atwin_resolve" in instructions
        assert "term_contention" in instructions
    finally:
        runtime.close()


def test_a_fresh_agent_must_sync_before_the_first_write(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        runtime.service.define(owner="alice", term="seed", definition="an existing event")
        tools, _ = _agent(runtime)
        with pytest.raises(LanguageSyncRequired):
            tools.define(term="dolphin", definition="an aquatic mammal")
        synced = tools.sync()
        assert synced["acked_cursor"] == synced["latest_cursor"]
        written = tools.define(
            term="dolphin", definition="an aquatic mammal", source="agent"
        )
        assert written["sense_id"] > 0
    finally:
        runtime.close()


def test_mcp_write_resolves_a_high_similarity_clarification(tmp_path):
    runtime = make_runtime(
        tmp_path, embedder=FakeEmbedder(), chat=FakeChat()
    )
    try:
        runtime.service.ingest(
            owner="alice",
            text="Roaming and wandering are both walking around.",
            definitions=[
                {"term": "roaming", "definition": "walking around without a route"},
                {
                    "term": "wandering",
                    "definition": "walking around without a route or aim",
                },
            ],
        )
        tools, _ = _agent(runtime)
        queue = tools.clarifications()
        assert queue
        tools.sync()
        result = tools.resolve_clarification(
            clarification_id=queue[0]["id"],
            resolution="same",
            note="same by high similarity",
        )
        assert result["status"] == "resolved"
    finally:
        runtime.close()


def test_write_tools_drive_define_ingest_act_handoff_and_resume(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        runtime.service.define(owner="alice", term="seed", definition="a starting point")
        runtime.taxonomy.create_class("alice", "Animal")
        tools, _ = _agent(runtime)
        tools.sync()
        defined = tools.define(term="dolphin", definition="an aquatic mammal")
        assert defined["source"] == "agent"
        ingested = tools.ingest(
            text="The dolphin is a mammal, not a fish.",
            definitions=[{"term": "mammal", "definition": "a class of animals"}],
        )
        assert ingested["observation_id"] > 0
        acted = tools.act(
            act="propose",
            term="dolphin",
            text="dolphin is a mammal",
            request_key="mcp-test-act",
        )
        assert acted["act"]["act"] == "propose"
        classified = tools.classify(term="dolphin", class_ref="Animal")
        assert classified["class"] == "Animal"
        handoff = tools.handoff(
            state={"task": "continue the taxonomy", "next": ["whale"]},
            note="from the test",
        )
        assert handoff["state_bytes"] > 0
        packet = tools.resume()
        assert packet["handoff_present"] is True
        assert packet["handoff"]["state"]["next"] == ["whale"]
        assert packet["handoff"]["state_digest"] == handoff["state_digest"]
    finally:
        runtime.close()
