from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
import traceback
from pathlib import Path

import pytest

from atwintology.app import build_runtime
from atwintology.config import load_config
from atwintology.errors import ConfigError
from conftest import FakeChat, FakeEmbedder, make_env, make_runtime
from test_api import request, serve


def _database_bytes(path: Path) -> bytes:
    content = path.read_bytes()
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.is_file():
            content += sidecar.read_bytes()
    return content


def test_stored_credential_is_a_hash_and_the_read_surface_omits_it(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        service = runtime.service
        identity = service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="hash check"
        )
        token = identity["token"]
        row = service.db.connection().execute(
            "SELECT token_hash, token_prefix FROM credentials WHERE id = ?",
            (identity["id"],),
        ).fetchone()
        assert row["token_hash"] == hashlib.sha256(token.encode("utf-8")).hexdigest()
        assert row["token_hash"] != token
        assert row["token_prefix"] == token[:12]

        listed = service.list_credentials("alice")
        assert [item["id"] for item in listed] == [identity["id"]]
        assert all("token" not in item for item in listed)
        assert all("token_hash" not in item for item in listed)
        assert token not in json.dumps(listed)
        database = runtime.config.db_path
    finally:
        runtime.close()
    assert token.encode("utf-8") not in _database_bytes(database)


def test_read_endpoints_never_return_credential_or_master_tokens(tmp_path, caplog):
    master = "master-secret-read-surface-sentinel"
    runtime = make_runtime(
        tmp_path, token=master, embedder=FakeEmbedder(), chat=FakeChat()
    )
    try:
        service = runtime.service
        service.create_owner("alice")
        service.ingest(
            owner="alice",
            text="The rigorous review is useful.",
            definitions=[{"term": "rigorous", "definition": "thorough"}],
        )
        identity = service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="read surface"
        )
        agent_token = identity["token"]
        master_headers = {"Authorization": f"Bearer {master}"}
        agent_headers = {"Authorization": f"Bearer {agent_token}"}
        paths = [
            "/api/v1/health",
            "/api/v1/me",
            "/api/v1/status",
            "/api/v1/owners",
            "/api/v1/lexicons?owner=alice",
            "/api/v1/overview?owner=alice&scope=human",
            "/api/v1/terms?owner=alice&scope=human",
            "/api/v1/term?owner=alice&scope=human&term=rigorous",
            "/api/v1/observations?owner=alice&scope=human",
            "/api/v1/grid?owner=alice&scope=human",
            "/api/v1/clarifications?owner=alice",
            "/api/v1/queue?owner=alice",
            "/api/v1/credentials?owner=alice",
            "/api/v1/language/updates?owner=alice",
            "/api/v1/language/agents?owner=alice",
        ]
        with caplog.at_level(logging.DEBUG, logger="atwintology"):
            with serve(runtime) as port:
                for path in paths:
                    status, _, payload, raw = request(
                        port, "GET", path, headers=master_headers
                    )
                    assert status == 200, (path, payload)
                    text = raw.decode("utf-8")
                    assert master not in text, path
                    assert agent_token not in text, path
                    assert "token_hash" not in text, path
                status, _, payload, raw = request(
                    port,
                    "GET",
                    "/api/v1/credentials?owner=alice",
                    headers=agent_headers,
                )
                assert status == 200
                assert [item["id"] for item in payload["credentials"]] == [identity["id"]]
                assert agent_token not in raw.decode("utf-8")
                assert "token_hash" not in raw.decode("utf-8")
        assert master not in caplog.text
        assert agent_token not in caplog.text
    finally:
        runtime.close()


def test_env_secrets_do_not_reach_the_database_or_diagnostics(tmp_path):
    master = "master-secret-env-sentinel"
    openai_key = "sk-live-env-sentinel"
    env = {
        "ATWINTOLOGY_HOME": str(tmp_path),
        "ATWINTOLOGY_TOKEN": master,
        "ATWINTOLOGY_OPENAI_KEY": openai_key,
        "ATWINTOLOGY_EMBED_PROVIDER": "hash",
        "ATWINTOLOGY_HASH_DIM": "64",
        "ATWINTOLOGY_LLM_PROVIDER": "none",
    }
    runtime = build_runtime(load_config(home=tmp_path, env=env))
    try:
        service = runtime.service
        service.create_owner("alice")
        service.ingest(
            owner="alice",
            text="The rigorous review is useful.",
            definitions=[{"term": "rigorous", "definition": "thorough"}],
        )
        identity = service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="env check"
        )
        token = identity["token"]
        public = runtime.config.public()
        diagnostics = {"status": service.status(probe=True), "public": public}
        rendered = json.dumps(diagnostics, default=str)
        assert "token" not in public
        assert "openai_key" not in public
        assert public["auth_required"] is True
        assert master not in rendered
        assert openai_key not in rendered
        assert token not in rendered
    finally:
        runtime.close()

    database = tmp_path / "lexicon.db"
    database_bytes = _database_bytes(database)
    assert master.encode("utf-8") not in database_bytes
    assert openai_key.encode("utf-8") not in database_bytes
    assert token.encode("utf-8") not in database_bytes

    process_env = os.environ.copy()
    process_env.update(env)
    result = subprocess.run(
        [sys.executable, "-m", "atwintology", "doctor", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=process_env,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert master not in result.stdout
    assert openai_key not in result.stdout
    assert token not in result.stdout
    assert master not in result.stderr
    assert openai_key not in result.stderr


def test_public_config_redacts_url_credentials_and_query_secrets(tmp_path):
    env = make_env(tmp_path, embed_provider="hash")
    env["ATWINTOLOGY_OPENAI_URL"] = (
        "http://api-user:url-userinfo-sentinel@127.0.0.1:1234/v1"
        "?api_key=query-sentinel#fragment-sentinel"
    )
    env["ATWINTOLOGY_OLLAMA_URL"] = (
        "http://ollama-user:ollama-userinfo-sentinel@localhost:11434"
    )
    public = load_config(home=tmp_path, env=env).public()
    rendered = json.dumps(public)
    for secret in (
        "url-userinfo-sentinel",
        "query-sentinel",
        "fragment-sentinel",
        "ollama-userinfo-sentinel",
    ):
        assert secret not in rendered
    assert public["openai_url"] == "http://127.0.0.1:1234/v1"
    assert public["ollama_url"] == "http://localhost:11434"


def test_bootstrap_and_auth_failures_do_not_echo_secrets(tmp_path, caplog):
    master = "master-secret-failure-sentinel"
    openai_key = "sk-live-failure-sentinel"
    broken_env = {
        "ATWINTOLOGY_HOME": str(tmp_path),
        "ATWINTOLOGY_TOKEN": master,
        "ATWINTOLOGY_OPENAI_KEY": openai_key,
        "ATWINTOLOGY_PORT": "not-a-port",
    }
    with pytest.raises(ConfigError) as caught:
        load_config(home=tmp_path, env=broken_env)
    rendered = "".join(
        traceback.format_exception(
            type(caught.value), caught.value, caught.value.__traceback__
        )
    )
    assert master not in rendered
    assert openai_key not in rendered

    runtime = make_runtime(
        tmp_path, token=master, embedder=FakeEmbedder(), chat=FakeChat()
    )
    try:
        service = runtime.service
        service.create_owner("alice")
        identity = service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="failure check"
        )
        agent_token = identity["token"]
        wrong = "atl_a_wrong-token-sentinel"
        headers = [
            f"Bearer {wrong}",
            "Bearer caf\u00e9",
            f"Basic {master}",
            f"Bearer {master}extra",
        ]
        with caplog.at_level(logging.DEBUG, logger="atwintology"):
            with serve(runtime) as port:
                for header in headers:
                    status, _, _, raw = request(
                        port,
                        "GET",
                        "/api/v1/owners",
                        headers={"Authorization": header},
                    )
                    body = raw.decode("utf-8")
                    assert status == 401, (header, status, body)
                    assert master not in body
                    assert agent_token not in body
                    assert wrong not in body
        assert master not in caplog.text
        assert agent_token not in caplog.text
        assert wrong not in caplog.text
        assert "caf\u00e9" not in caplog.text
    finally:
        runtime.close()
