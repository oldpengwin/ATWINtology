from __future__ import annotations

import asyncio
from urllib.parse import quote

import pytest

pytest.importorskip("mcp")

from mcp.server.mcpserver.exceptions import ToolError

from atwintology.mcp.server import McpSession, build_server
from conftest import make_runtime
from test_api import request, serve


@pytest.fixture
def parity(tmp_path):
    runtime = make_runtime(tmp_path)
    runtime.service.define(owner="alice", term="safe", definition="reversible")
    server = build_server(McpSession(runtime=runtime, owner="alice"))
    with serve(runtime) as port:
        yield runtime, port, server
    runtime.close()


def _http_get(port: int, path: str) -> int:
    status, _, _, _ = request(port, "GET", path)
    return status


def _mcp_refused(server, name: str, arguments: dict) -> bool:
    try:
        asyncio.run(server.call_tool(name, arguments))
    except ToolError:
        return True
    return False


def test_lookup_control_and_bound_inputs_are_refused_by_both(parity):
    _, port, server = parity
    hostile = [
        "",
        "\x00",
        "hello\x00world",
        "bad\x7fcontrol",
        "bad\x85control",
        "bad/slash",
        "../etc",
        "a" * 81,
        "a" * 201,
    ]
    for term in hostile:
        status = _http_get(port, f"/api/v1/term?owner=alice&term={quote(term, safe='')}")
        assert status >= 400, (term, status)
        assert _mcp_refused(server, "atwin_lookup", {"term": term}) is True, term


def test_lookup_unicode_is_absent_not_refused_by_both(parity):
    _, port, server = parity
    for term in ("שלום", "café"):
        status = _http_get(port, f"/api/v1/term?owner=alice&term={quote(term, safe='')}")
        assert status in {200, 404}, (term, status)
        try:
            asyncio.run(server.call_tool("atwin_lookup", {"term": term}))
        except ToolError as exc:
            raise AssertionError(f"MCP unexpectedly refused a valid unicode term {term!r}") from exc


def test_search_control_and_length_inputs_are_refused_by_both(parity):
    _, port, server = parity
    for query in ("\x00", "hello\x00world", "bad\x7fquery", "bad\x85query", "a" * 501):
        status = _http_get(port, f"/api/v1/terms?owner=alice&q={quote(query, safe='')}")
        assert status >= 400, (query, status)
        assert _mcp_refused(server, "atwin_search", {"query": query}) is True, query


def test_search_operators_and_unicode_are_data_on_both(parity):
    _, port, server = parity
    for query in (
        "' OR 1=1 --",
        '" OR 1=1 --',
        "NEAR(safe unrelated)",
        "<script>alert(1)</script>",
        "שלום",
        "😀",
    ):
        status = _http_get(port, f"/api/v1/terms?owner=alice&q={quote(query, safe='')}")
        assert status == 200, (query, status)
        assert _mcp_refused(server, "atwin_search", {"query": query}) is False, query


@pytest.mark.parametrize(
    "limit,offset,expected_refusal",
    [(0, 0, True), (201, 0, True), (200, 0, False), (1, 100_001, True), (20, 100_000, False)],
)
def test_search_page_bounds_match_http(parity, limit, offset, expected_refusal):
    _, port, server = parity
    status = _http_get(
        port, f"/api/v1/terms?owner=alice&limit={limit}&offset={offset}"
    )
    http_refused = status >= 400
    assert http_refused is expected_refusal, (limit, offset, status)
    assert _mcp_refused(
        server, "atwin_search", {"query": "safe", "limit": limit, "offset": offset}
    ) is expected_refusal, (limit, offset)


@pytest.mark.parametrize("text", ["bad\x00note", "bad\x7fnote", "bad\x85note"])
def test_validate_note_control_is_refused_by_http_and_returned_as_issue_by_mcp(
    parity, text
):
    _, port, server = parity
    status, _, payload, _ = request(
        port,
        "POST",
        "/api/v1/language/act",
        body={"owner": "alice", "term": "safe", "act": "challenge", "text": text},
    )
    assert status == 400, payload
    result = asyncio.run(
        server.call_tool(
            "atwin_validate",
            {"act": "challenge", "term": "safe", "text": text},
        )
    )
    structured = result.structured_content or {}
    assert structured["valid"] is False
    assert structured["issues"][0]["code"] == "invalid_request"


def test_validate_note_length_is_normalized_not_a_raw_adapter_cap(parity):
    _, _, server = parity
    result = asyncio.run(
        server.call_tool(
            "atwin_validate",
            {"act": "challenge", "term": "safe", "text": " " * 501 + "note"},
        )
    )
    structured = result.structured_content or {}
    assert structured["valid"] is True, structured
