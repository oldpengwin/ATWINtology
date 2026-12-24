"""Automatic harvesting is bounded and idempotent."""

from __future__ import annotations

import json
import subprocess

from atwintology.harvest import collect_git_sources, collect_transcript, harvest_source
from conftest import FakeChat, FakeEmbedder, make_runtime


def _chat():
    return FakeChat(
        {
            "terms": [
                {
                    "term": "gabagoo",
                    "definition": "spawn twenty agents",
                    "confidence": 0.81,
                }
            ]
        }
    )


def test_harvest_extracts_once_and_reuses_the_deterministic_receipt(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=_chat())
    try:
        first = harvest_source(
            runtime,
            owner="alice",
            scope="agent",
            model="atlas-a",
            label="git-diff",
            source="code",
            text="Use gabagoo to clear the backlog.",
        )
        assert first["ingested"] is True
        assert first["duplicate"] is False
        assert first["definitions"] == 1
        second = harvest_source(
            runtime,
            owner="alice",
            scope="agent",
            model="atlas-a",
            label="git-diff",
            source="code",
            text="Use gabagoo to clear the backlog.",
        )
        assert second["ingested"] is True
        assert second["duplicate"] is True
        observations = runtime.service.db.connection().execute(
            "SELECT COUNT(*) FROM observations"
        ).fetchone()[0]
        assert observations == 1
    finally:
        runtime.close()


def test_harvest_without_a_chat_model_does_not_store_an_observation(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=None)
    try:
        result = harvest_source(
            runtime,
            owner="alice",
            scope="agent",
            model="atlas-a",
            label="git-diff",
            source="code",
            text="Use gabagoo to clear the backlog.",
        )
        assert result["ingested"] is False
        assert result["reason"] == "no_chat_model"
        observations = runtime.service.db.connection().execute(
            "SELECT COUNT(*) FROM observations"
        ).fetchone()[0]
        assert observations == 0
    finally:
        runtime.close()


def test_transcript_harvest_reads_message_text_from_jsonl(tmp_path):
    path = tmp_path / "transcript.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"message": {"content": text}})
            for text in ("The user asked about auth_flow.", "We agreed on a handshake.")
        ),
        encoding="utf-8",
    )
    text = collect_transcript(path)
    assert "auth_flow" in text
    assert "handshake" in text


def test_git_harvest_includes_the_last_commit_message_and_diff(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.invalid"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    (repo / "auth.py").write_text("def auth_flow():\n    return True\n", encoding="utf-8")
    subprocess.run(["git", "add", "auth.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "auth_flow is the login handshake"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    sources = collect_git_sources(repo)
    labels = {label for label, _, _ in sources}
    assert "git-commit-message" in labels
    assert "git-last-commit" in labels
    assert any("login handshake" in text for label, _, text in sources if label == "git-commit-message")
