from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from atwintology.errors import ConfigError, ValidationError
from atwintology.lexicon import LexiconService
from atwintology.retrieval import RetrievalService
from conftest import FakeChat, FakeEmbedder, make_runtime


def test_reindex_rebuilds_every_vector_in_a_new_space(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(dim=6), chat=FakeChat())
    try:
        service = runtime.service
        service.ingest(
            owner="alice",
            text="rigorous review",
            observed_at=1_800_000_000_000,
            definitions=[
                {"term": "rigorous", "definition": "thorough"},
                {"term": "review", "definition": "a second set of eyes"},
            ],
        )
        before = service.db.connection().execute(
            "SELECT definition_vector, dim FROM senses LIMIT 1"
        ).fetchone()
        assert before["dim"] == 6
        with pytest.raises(ValidationError):
            service.reindex()

        replacement = LexiconService(
            runtime.config,
            embedder=FakeEmbedder(dim=8),
            reconfigure_embedding=True,
        )
        result = replacement.reindex()
        assert result["provider"] == "fake"
        assert result["dim"] == 8
        assert result["reembedded"] >= 3
        connection = replacement.db.connection()
        sense = connection.execute(
            "SELECT definition_vector, dim FROM senses LIMIT 1"
        ).fetchone()
        assert sense["dim"] == 8
        assert len(sense["definition_vector"]) == 8 * 4
        observation = connection.execute("SELECT dim FROM observations LIMIT 1").fetchone()
        assert observation["dim"] == 8
        assert replacement.models.status()["embedding"]["dim"] == 8

        fresh = RetrievalService(replacement)
        assert fresh.search("alice", query="verifiable", limit=5)["items"]
        assert fresh.detail("alice", term="rigorous")["senses"]

        # A still-running service with the old space refuses further embeddings.
        with pytest.raises(ConfigError):
            service.define(owner="alice", term="rigorous", definition="still old")
    finally:
        runtime.close()


def test_reindex_cli_changes_hash_space_and_keeps_data(tmp_path):
    env = os.environ.copy()
    env.update(
        {
            "ATWINTOLOGY_HOME": str(tmp_path),
            "ATWINTOLOGY_EMBED_PROVIDER": "hash",
            "ATWINTOLOGY_HASH_DIM": "64",
            "ATWINTOLOGY_LLM_PROVIDER": "none",
            "PYTHONIOENCODING": "utf-8",
        }
    )

    def run(*args: str):
        return subprocess.run(
            [sys.executable, "-m", "atwintology", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=120,
        )

    assert run("init", "--owner", "alice").returncode == 0
    assert run("ingest", "--owner", "alice", "--text", "rigorous review").returncode == 0
    result = run("reindex", "--provider", "hash", "--model", "hash-96", "--json")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["dim"] == 96
    assert payload["backup"]
    result = run("doctor", "--json")
    assert result.returncode == 0, result.stderr
    status = json.loads(result.stdout)
    assert status["status"]["models"]["embedding"]["dim"] == 96
    result = run("search", "rigorous", "--owner", "alice", "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["items"]
