from __future__ import annotations

import asyncio
import json
import os
import sys

import pytest

pytest.importorskip("mcp")

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from conftest import make_env, make_runtime, mcp_tool_golden_path


def _seed(home) -> None:
    runtime = make_runtime(home)
    try:
        runtime.service.define(owner="alice", term="rigorous", definition="thorough")
    finally:
        runtime.close()


async def _handshake(home) -> None:
    env = {
        **os.environ,
        **make_env(home, embed_provider="hash"),
        "ATWINTOLOGY_TOKEN": "",
        "ATWINTOLOGY_MCP_TOKEN": "",
    }
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "atwintology.mcp", "--owner", "alice", "--home", str(home)],
        env=env,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            initialized = await session.initialize()
            assert initialized.server_info.name == "atwintology"
            assert "read-only" in (initialized.instructions or "")
            tools = await session.list_tools()
            names = {tool.name for tool in tools.tools}
            assert {
                "atwin_lookup",
                "atwin_search",
                "atwin_suggest",
                "atwin_stats",
                "atwin_validate",
            } <= names
            golden = json.loads(mcp_tool_golden_path().read_text(encoding="utf-8"))
            assert {
                tool.name: tool.model_dump(by_alias=True, exclude_none=True)
                for tool in sorted(tools.tools, key=lambda item: item.name)
            } == golden

            stats = await session.call_tool("atwin_stats", {})
            assert stats.is_error is False
            structured = stats.structured_content or {}
            assert structured["owner"] == "alice"
            assert structured["lexicon"]["counts"]["terms"] >= 1

            found = await session.call_tool(
                "atwin_lookup", {"term": "rigorous"}
            )
            assert found.is_error is False
            assert (found.structured_content or {})["found"] is True


def test_mcp_stdio_handshake_and_tools(tmp_path):
    _seed(tmp_path)
    asyncio.run(_handshake(tmp_path))
