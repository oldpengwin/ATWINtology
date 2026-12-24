"""Branch and worktree workspaces inherit main and merge only their revisions."""

from __future__ import annotations

import subprocess

import pytest

from atwintology.app import build_runtime
from atwintology.config import load_config
from atwintology.errors import ConfigError
from atwintology.workspace import detect_git_workspace, merge_workspace
from conftest import make_env


def _runtime(home, env, workspace):
    return build_runtime(load_config(home=home, env=env, workspace=workspace))


def test_branch_definition_is_isolated_until_merge(tmp_path):
    env = make_env(tmp_path, embed_provider="hash", semantics="off")
    main = _runtime(tmp_path, env, "main")
    main.service.define(
        owner="alice", scope="human", term="auth_flow", definition="login handshake"
    )
    main.close()

    branch = _runtime(tmp_path, env, "feat/oauth")
    branch.service.define(
        owner="alice",
        scope="human",
        term="auth_flow",
        definition="login handshake with PKCE",
    )
    branch.close()

    before = _runtime(tmp_path, env, "main")
    assert before.retrieval.detail("alice", term="auth_flow")["senses"][0]["definition"] == "login handshake"
    before.close()

    merged = merge_workspace(
        load_config(home=tmp_path, env=env, workspace="main"),
        source_workspace="feat/oauth",
        owner="alice",
    )
    assert merged["applied"] == 1
    after = _runtime(tmp_path, env, "main")
    assert after.retrieval.detail("alice", term="auth_flow")["senses"][0]["definition"] == "login handshake with PKCE"
    after.close()

    again = merge_workspace(
        load_config(home=tmp_path, env=env, workspace="main"),
        source_workspace="feat/oauth",
        owner="alice",
    )
    assert again["applied"] == 0
    assert again["skipped"] == 1


def test_merge_skips_a_sense_changed_on_both_sides_and_can_overwrite(tmp_path):
    env = make_env(tmp_path, embed_provider="hash", semantics="off")
    main = _runtime(tmp_path, env, "main")
    main.service.define(
        owner="alice", scope="human", term="auth_flow", definition="login handshake"
    )
    main.close()

    branch = _runtime(tmp_path, env, "feat/oauth")
    branch.service.define(
        owner="alice",
        scope="human",
        term="auth_flow",
        definition="branch handshake",
        mode="update",
        sense_id=1,
    )
    branch.close()

    main = _runtime(tmp_path, env, "main")
    main.service.define(
        owner="alice",
        scope="human",
        term="auth_flow",
        definition="main handshake",
        mode="update",
        sense_id=1,
    )
    main.close()

    skipped = merge_workspace(
        load_config(home=tmp_path, env=env, workspace="main"),
        source_workspace="feat/oauth",
        owner="alice",
    )
    assert skipped["applied"] == 0
    assert skipped["skipped"] == 1
    current = _runtime(tmp_path, env, "main")
    assert current.retrieval.detail("alice", term="auth_flow")["senses"][0]["definition"] == "main handshake"
    current.close()

    overwritten = merge_workspace(
        load_config(home=tmp_path, env=env, workspace="main"),
        source_workspace="feat/oauth",
        owner="alice",
        strategy="overwrite",
    )
    assert overwritten["applied"] == 1
    current = _runtime(tmp_path, env, "main")
    assert current.retrieval.detail("alice", term="auth_flow")["senses"][0]["definition"] == "branch handshake"
    current.close()


def test_workspace_detection_uses_the_git_branch(tmp_path):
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
    (repo / "README.md").write_text("test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "checkout", "-b", "feat/oauth"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    assert detect_git_workspace(repo) == "feat/oauth"


def test_an_explicit_db_override_refuses_a_branch_workspace(tmp_path):
    env = make_env(tmp_path, embed_provider="hash", semantics="off")
    env["ATWINTOLOGY_DB"] = str(tmp_path / "explicit.db")
    with pytest.raises(ConfigError):
        load_config(home=tmp_path, env=env, workspace="feat/oauth")


def test_workspace_store_is_a_separate_file(tmp_path):
    env = make_env(tmp_path, embed_provider="hash", semantics="off")
    main_config = load_config(home=tmp_path, env=env, workspace="main")
    branch_config = load_config(home=tmp_path, env=env, workspace="feat/oauth")
    assert main_config.db_path != branch_config.db_path
    assert main_config.db_path.parent != branch_config.db_path.parent
