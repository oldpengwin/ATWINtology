from __future__ import annotations

import asyncio
import json

import pytest

pytest.importorskip("mcp")

from mcp.server.mcpserver.exceptions import ToolError

from atwintology.errors import AtwintologyError, ValidationError
from atwintology.mcp.server import ActTarget, AtwinMcpTools, McpSession, build_server
from conftest import make_runtime, mcp_tool_golden_path
from test_api import request, serve


def _contract(tools) -> dict:
    return {
        tool.name: tool.model_dump(by_alias=True, exclude_none=True)
        for tool in sorted(tools, key=lambda item: item.name)
    }


def _seed(runtime) -> None:
    runtime.service.define(owner="alice", term="rigorous", definition="thorough and verifiable")
    runtime.service.define(owner="alice", term="review", definition="a second set of eyes")


def _tools(runtime, **session_kwargs) -> AtwinMcpTools:
    return AtwinMcpTools(McpSession(runtime=runtime, owner="alice", **session_kwargs))


def test_read_tools_return_structured_evidence(runtime):
    _seed(runtime)
    tools = _tools(runtime)
    looked_up = tools.lookup("rigorous")
    assert looked_up["found"] is True
    assert looked_up["owner"] == "alice"
    assert looked_up["term"]
    assert looked_up["senses"][0]["definition"] == "thorough and verifiable"

    found = tools.lookup("current-definition")
    assert found == {
        "found": False,
        "owner": "alice",
        "scope": "human",
        "model": None,
        "term": "current-definition",
    }

    searched = tools.search("rigorous", limit=5)
    assert searched["query"] == "rigorous"
    assert searched["items"]
    assert "score" in searched["items"][0]
    suggested = tools.suggest("rigorous", limit=3)
    assert suggested["items"]

    stats = tools.stats()
    assert stats["owner"] == "alice"
    assert stats["scope"] == "human"
    assert stats["lexicon"]["counts"]["terms"] >= 2
    assert stats["language"]["owner_id"] == "alice"
    assert stats["language"]["latest_cursor"] >= 2


def test_semantic_tools_are_read_only_and_owner_scoped(runtime):
    _seed(runtime)
    tools = _tools(runtime)
    connection = runtime.service.db.connection()
    before = connection.execute(
        "SELECT value FROM meta WHERE key = 'mutation_epoch'"
    ).fetchone()[0]
    described = tools.describe()
    assert described["vocabulary"]
    assert any(item["label"] == "Sense" for item in described["classes"])
    report = tools.validate_ontology()
    assert report["conforms"] is True
    assert report["owl"]["consistent"] is True
    result = tools.sparql(
        "SELECT ?term WHERE { ?term a atw:Term } ORDER BY ?term",
        limit=5,
    )
    assert result["row_count"] >= 2
    assert result["truncated"] is False
    after = connection.execute(
        "SELECT value FROM meta WHERE key = 'mutation_epoch'"
    ).fetchone()[0]
    assert before == after
    with pytest.raises(ValidationError):
        tools.sparql("SELECT * WHERE { ?s atw:supersedes+ ?o }")


def test_server_exposes_read_only_tools_with_owner_and_lane_instructions(runtime):
    server = build_server(McpSession(runtime=runtime, owner="alice", scope="collated"))
    result = asyncio.run(server.list_tools())
    by_name = {tool.name: tool for tool in result}
    assert set(by_name) == {
        "atwin_lookup",
        "atwin_search",
        "atwin_suggest",
        "atwin_stats",
        "atwin_validate",
        "atwin_resume",
        "atwin_updates",
        "atwin_taxonomy",
        "atwin_clarifications",
        "atwin_describe",
        "atwin_validate_ontology",
        "atwin_sparql",
    }
    for tool in by_name.values():
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
    instructions = server.instructions or ""
    assert "read-only" in instructions
    assert "atwin_clarifications" in instructions
    assert "owner 'alice'" in instructions
    assert "collated" in instructions
    assert set(by_name).isdisjoint(
        {
            "atwin_sync",
            "atwin_ingest",
            "atwin_define",
            "atwin_record",
            "atwin_act",
            "atwin_handoff",
            "atwin_classify",
            "atwin_unclassify",
            "atwin_resolve",
            "atwin_token",
            "atwin_credential",
        }
    )


def test_tool_contract_matches_the_golden_schema(runtime):
    server = build_server(McpSession(runtime=runtime, owner="alice"))
    result = asyncio.run(server.list_tools())
    golden = json.loads(mcp_tool_golden_path().read_text(encoding="utf-8"))
    assert _contract(result) == golden


def test_atwin_validate_does_not_touch_auth_or_language_tables(runtime):
    runtime.service.define(owner="alice", term="safe", definition="reversible")
    credential = runtime.service.create_credential(
        "alice", kind="agent", model="atlas-4b", label="read only"
    )
    with runtime.service.db.transaction():
        runtime.service.db.connection().execute(
            "UPDATE credentials SET last_used_at = 123 WHERE id = ?",
            (credential["id"],),
        )
    connection = runtime.service.db.connection()
    before_events = connection.execute(
        "SELECT COUNT(*) FROM language_events"
    ).fetchone()[0]
    before_acts = connection.execute(
        "SELECT COUNT(*) FROM language_acts"
    ).fetchone()[0]
    server = build_server(
        McpSession(runtime=runtime, owner="alice", token=credential["token"])
    )
    asyncio.run(
        server.call_tool(
            "atwin_validate",
            {"act": "challenge", "term": "safe", "text": "read-only note"},
        )
    )
    assert connection.execute(
        "SELECT last_used_at FROM credentials WHERE id = ?", (credential["id"],)
    ).fetchone()["last_used_at"] == 123
    assert connection.execute("SELECT COUNT(*) FROM language_events").fetchone()[0] == before_events
    assert connection.execute("SELECT COUNT(*) FROM language_acts").fetchone()[0] == before_acts


def test_tool_errors_are_safe_labels(runtime):
    server = build_server(McpSession(runtime=runtime, owner="alice"))
    with pytest.raises(ToolError) as failure:
        asyncio.run(server.call_tool("atwin_lookup", {"term": "\x00"}))
    message = str(failure.value)
    assert "invalid_request" in message
    assert "Traceback" not in message


def test_mcp_auth_owner_and_revocation_are_enforced(tmp_path):
    runtime = make_runtime(tmp_path, token="master")
    try:
        _seed(runtime)
        no_token = _tools(runtime, auth_required=True)
        with pytest.raises(ToolError):
            no_token.stats()

        master = _tools(runtime, token="master", auth_required=True)
        assert master.stats()["owner"] == "alice"

        identity = runtime.service.create_credential(
            owner="alice", kind="agent", model="atlas", label="MCP test"
        )
        agent = _tools(runtime, token=identity["token"], auth_required=True)
        assert agent.stats()["owner"] == "alice"

        wrong_owner = AtwinMcpTools(
            McpSession(
                runtime=runtime,
                owner="bob",
                token=identity["token"],
                auth_required=True,
            )
        )
        with pytest.raises(ToolError):
            wrong_owner.stats()

        runtime.service.revoke_credential(identity["id"])
        with pytest.raises(ToolError):
            agent.stats()
    finally:
        runtime.close()


def _agent(runtime, model: str = "atlas"):
    identity = runtime.service.create_credential(
        owner="alice", kind="agent", model=model, label="MCP grammar"
    )
    return identity, runtime.service.authenticate(identity["token"])


def _sync(runtime, principal, client_id: str = "a-1") -> None:
    updates = runtime.service.language_updates(
        owner="alice", principal=principal, since=0, client_id=client_id
    )
    runtime.service.language_ack(
        owner="alice",
        principal=principal,
        client_id=client_id,
        cursor=updates["latest_cursor"],
    )


def test_validate_language_act_is_read_only(runtime):
    _seed(runtime)
    identity, agent = _agent(runtime)
    _sync(runtime, agent)
    before_status = runtime.service.language_status(owner_id="alice")
    before_lexicons = {
        item["id"] for item in runtime.service.list_lexicons("alice")
    }
    tools = AtwinMcpTools(
        McpSession(runtime=runtime, owner="alice", token=identity["token"])
    )
    result = tools.validate(
        act="challenge",
        term="rigorous",
        text="Which rigorous meaning?",
        to=ActTarget(model="atlas"),
        client_id="a-1",
    )
    after_status = runtime.service.language_status(owner_id="alice")
    after_lexicons = {
        item["id"] for item in runtime.service.list_lexicons("alice")
    }
    assert result["valid"] is True
    assert result["read_only"] is True
    assert result["deduplicated"] is False
    assert result["issues"] == []
    assert result["resolved"]["act"] == "challenge"
    assert result["resolved"]["term"] == "rigorous"
    assert result["resolved"]["to"]["model"] == "atlas"
    assert result["actor"]["kind"] == "agent"
    assert result["actor"]["model"] == "atlas"
    assert result["current_cursor"] == before_status["latest_cursor"]
    assert after_status["act_count"] == before_status["act_count"]
    assert after_status["event_count"] == before_status["event_count"]
    assert after_status["latest_cursor"] == before_status["latest_cursor"]
    # The dry path does not auto-create the actor's agent lexicon.
    assert after_lexicons == before_lexicons


def test_validate_reports_sync_gate(runtime):
    _seed(runtime)
    identity, _agent_principal = _agent(runtime)
    before = runtime.service.language_status(owner_id="alice")
    tools = AtwinMcpTools(
        McpSession(runtime=runtime, owner="alice", token=identity["token"])
    )
    result = tools.validate(act="challenge", term="rigorous", client_id="a-1")
    after = runtime.service.language_status(owner_id="alice")
    assert result["valid"] is False
    assert result["read_only"] is True
    issue = result["issues"][0]
    assert issue["code"] == "language_sync_required"
    assert issue["cursor"] == 0
    assert issue["latest_cursor"] == before["latest_cursor"]
    assert result["current_cursor"] == before["latest_cursor"]
    assert after["act_count"] == before["act_count"]
    assert after["event_count"] == before["event_count"]


def test_validate_returns_structured_grammar_issues(runtime):
    _seed(runtime)
    identity, agent = _agent(runtime)
    _sync(runtime, agent)
    tools = AtwinMcpTools(
        McpSession(runtime=runtime, owner="alice", token=identity["token"])
    )
    before = runtime.service.language_status(owner_id="alice")

    unknown = tools.validate(act="challenge", term="not-in-the-lexicon", client_id="a-1")
    assert unknown["valid"] is False
    assert unknown["issues"][0]["code"] == "not_found"

    cross_owner = tools.validate(
        act="challenge",
        term="rigorous",
        to=ActTarget(owner="bob"),
        client_id="a-1",
    )
    assert cross_owner["valid"] is False
    assert cross_owner["issues"][0]["code"] == "forbidden"

    bad_sense = tools.validate(
        act="challenge", term="rigorous", sense_id=999_999, client_id="a-1"
    )
    assert bad_sense["valid"] is False
    assert bad_sense["issues"][0]["code"] == "not_found"

    bad_act = tools.validate(act="shout", term="rigorous", client_id="a-1")
    assert bad_act["valid"] is False
    assert bad_act["issues"][0]["code"] == "invalid_request"

    bad_reply = tools.validate(
        act="challenge",
        term="rigorous",
        reply_to="lact_missing",
        client_id="a-1",
    )
    assert bad_reply["valid"] is False
    assert bad_reply["issues"][0]["code"] == "invalid_request"

    after = runtime.service.language_status(owner_id="alice")
    assert after["act_count"] == before["act_count"]
    assert after["event_count"] == before["event_count"]


def test_validate_matches_http_grammar_and_lane(tmp_path):
    runtime = make_runtime(tmp_path, token="master")
    try:
        runtime.service.define(owner="alice", term="rigorous", definition="thorough")
        identity, agent = _agent(runtime)
        _sync(runtime, agent)
        headers = {
            "Authorization": f"Bearer {identity['token']}",
            "X-Atwin-Agent-Id": "a-1",
        }
        with serve(runtime) as port:
            tools = AtwinMcpTools(
                McpSession(
                    runtime=runtime,
                    owner="alice",
                    token=identity["token"],
                    auth_required=True,
                )
            )
            validated = tools.validate(
                act="challenge",
                term="rigorous",
                text="Which rigorous meaning?",
                to=ActTarget(model="atlas"),
                client_id="a-1",
                request_key="http-parity-1",
            )
            assert validated["valid"] is True

            status, _, act, _ = request(
                port,
                "POST",
                "/api/v1/language/act",
                body={
                    "owner": "alice",
                    "term": "rigorous",
                    "act": "challenge",
                    "text": "Which rigorous meaning?",
                    "to": {"model": "atlas"},
                    "request_id": "http-parity-1",
                },
                headers=headers,
            )
            assert status == 201, act
            assert act["id"].startswith("lact_")
            tools_after = AtwinMcpTools(
                McpSession(
                    runtime=runtime,
                    owner="alice",
                    token=identity["token"],
                    auth_required=True,
                )
            )
            deduplicated = tools_after.validate(
                act="confirm",
                term="rigorous",
                request_key="http-parity-1",
                client_id="a-1",
            )
            assert deduplicated["valid"] is True
            assert deduplicated["deduplicated"] is True
            assert deduplicated["existing_act"]["id"] == act["id"]

            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/language/act",
                body={
                    "owner": "alice",
                    "term": "rigorous",
                    "act": "challenge",
                    "to": {"owner": "bob"},
                },
                headers=headers,
            )
            assert status == 403, payload
            assert payload["error"]["code"] == "forbidden"
            cross = tools.validate(
                act="challenge",
                term="rigorous",
                to=ActTarget(owner="bob"),
                client_id="a-1",
            )
            assert cross["issues"][0]["code"] == "forbidden"

            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/language/act",
                body={
                    "owner": "alice",
                    "term": "not-in-the-lexicon",
                    "act": "challenge",
                },
                headers=headers,
            )
            assert status == 404, payload
            missing = tools.validate(
                act="challenge", term="not-in-the-lexicon", client_id="a-1"
            )
            assert missing["issues"][0]["code"] == "not_found"
    finally:
        runtime.close()


def test_atwin_validate_tool_returns_issues_not_mcp_errors(runtime):
    _seed(runtime)
    identity, _agent_principal = _agent(runtime)
    server = build_server(
        McpSession(runtime=runtime, owner="alice", token=identity["token"])
    )
    result = asyncio.run(
        server.call_tool(
            "atwin_validate",
            {"act": "challenge", "term": "rigorous", "client_id": "a-1"},
        )
    )
    assert result.is_error is False
    structured = result.structured_content or {}
    assert structured["valid"] is False
    assert structured["issues"][0]["code"] == "language_sync_required"


def test_read_lane_and_owner_parity_with_http(tmp_path):
    runtime = make_runtime(tmp_path, token="master")
    try:
        runtime.service.define(owner="alice", term="rigorous", definition="thorough")
        identity = runtime.service.create_credential(
            owner="alice", kind="agent", model="atlas", label="MCP parity"
        )
        token = identity["token"]
        headers = {"Authorization": f"Bearer {token}"}
        with serve(runtime) as port:
            status, _, overview, _ = request(
                port,
                "GET",
                "/api/v1/overview?owner=alice&scope=human",
                headers=headers,
            )
            assert status == 200, overview
            tools = _tools(
                runtime,
                scope="human",
                token=token,
                auth_required=True,
            )
            assert tools.stats(scope="human")["lexicon"] == overview

            status, _, detail, _ = request(
                port,
                "GET",
                "/api/v1/term?owner=alice&scope=human&term=rigorous",
                headers=headers,
            )
            assert status == 200, detail
            looked_up = tools.lookup("rigorous", scope="human")
            assert looked_up["term"] == detail["term"]
            assert looked_up["senses"] == detail["senses"]

            status, _, payload, _ = request(
                port,
                "GET",
                "/api/v1/overview?owner=bob&scope=human",
                headers=headers,
            )
            assert status == 403, payload
            wrong_owner = AtwinMcpTools(
                McpSession(
                    runtime=runtime,
                    owner="bob",
                    token=token,
                    auth_required=True,
                )
            )
            with pytest.raises(ToolError):
                wrong_owner.stats()

            status, _, payload, _ = request(
                port,
                "GET",
                "/api/v1/overview?owner=alice&scope=agent",
                headers=headers,
            )
            assert status == 400, payload
            with pytest.raises(AtwintologyError):
                tools.stats(scope="agent")

            runtime.service.revoke_credential(identity["id"])
            status, _, payload, _ = request(
                port,
                "GET",
                "/api/v1/overview?owner=alice&scope=human",
                headers=headers,
            )
            assert status == 401, payload
            with pytest.raises(ToolError):
                tools.stats(scope="human")
    finally:
        runtime.close()
