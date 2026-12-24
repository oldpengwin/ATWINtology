"""The core lexicon and approval boundary stay explicit when semantics are off."""

from __future__ import annotations

import asyncio
import importlib.util

import pytest

from atwintology.errors import SemanticUnavailable
from conftest import make_env, make_runtime
from test_api import request, serve


def _runtime(tmp_path):
    return make_runtime(tmp_path, semantics="off")


def test_the_core_imports_and_runs_when_semantics_are_actually_absent(tmp_path):
    if any(importlib.util.find_spec(name) for name in ("rdflib", "pyshacl", "owlrl")):
        pytest.skip("the semantic extra is installed in this environment")
    runtime = make_runtime(tmp_path, semantics="auto")
    try:
        assert runtime.semantics.available is False
        assert runtime.semantics.status()["enabled"] is False
    finally:
        runtime.close()


def test_semantics_on_without_the_extra_is_a_configuration_error(tmp_path):
    if any(importlib.util.find_spec(name) for name in ("rdflib", "pyshacl", "owlrl")):
        pytest.skip("the semantic extra is installed in this environment")
    from atwintology.config import load_config
    from atwintology.db import Database
    from atwintology.errors import ConfigError
    from atwintology.semantics_gate import load_semantics

    config = load_config(
        home=tmp_path,
        env=make_env(tmp_path, embed_provider="hash", semantics="on"),
    )
    database = Database(config.db_path)
    database.initialize()
    try:
        with pytest.raises(ConfigError):
            load_semantics(config, database)
    finally:
        database.close()


def test_core_lexicon_works_without_the_semantic_extra(tmp_path):
    runtime = _runtime(tmp_path)
    try:
        assert runtime.semantics.available is False
        assert runtime.semantics.status()["enabled"] is False
        written = runtime.service.define(
            owner="alice", term="rigorous", definition="thorough and verifiable"
        )
        assert written["sense_id"] == 1
        found = runtime.retrieval.detail("alice", term="rigorous")
        assert found["senses"][0]["definition"] == "thorough and verifiable"
        grid = runtime.retrieval.grid("alice")
        assert grid["count"] == 1
        with pytest.raises(SemanticUnavailable):
            runtime.service.approve(owner="alice", sense_id=1)
    finally:
        runtime.close()


def test_semantic_routes_report_an_explicit_unavailable_state(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.service.define(
        owner="alice", term="rigorous", definition="thorough and verifiable"
    )
    try:
        with serve(runtime) as port:
            status, _, payload, _ = request(
                port, "GET", "/api/v1/ontology?owner=alice"
            )
            assert status == 200
            assert payload["enabled"] is False
            assert "semantics" in payload["install"]

            for method, path, body in (
                ("GET", "/api/v1/ontology/validate?owner=alice", None),
                (
                    "POST",
                    "/api/v1/ontology/sparql",
                    {"owner": "alice", "query": "ASK { ?s ?p ?o }"},
                ),
                ("POST", "/api/v1/approve", {"owner": "alice", "sense_id": 1}),
            ):
                status, _, payload, _ = request(port, method, path, body=body)
                assert status == 503, payload
                assert payload["error"]["code"] == "semantic_unavailable"
    finally:
        runtime.close()


def test_mcp_omits_semantic_tools_when_the_extra_is_absent(tmp_path):
    pytest.importorskip("mcp")
    from atwintology.mcp.server import McpSession, build_server

    runtime = _runtime(tmp_path)
    try:
        server = build_server(McpSession(runtime=runtime, owner="alice"))
        names = {tool.name for tool in asyncio.run(server.list_tools())}
        assert names == {
            "atwin_lookup",
            "atwin_search",
            "atwin_suggest",
            "atwin_stats",
            "atwin_validate",
            "atwin_resume",
            "atwin_updates",
            "atwin_taxonomy",
            "atwin_clarifications",
        }
        assert "not installed" in (server.instructions or "")
    finally:
        runtime.close()
