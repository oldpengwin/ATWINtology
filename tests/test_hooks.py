"""Hook entry points inject only new feed events and keep a local cursor."""

from __future__ import annotations

import io
import json
import sys

from atwintology import hooks
from atwintology.app import build_runtime
from atwintology.config import load_config
from conftest import make_env


def test_delta_hook_injects_new_events(tmp_path, monkeypatch, capsys):
    env = make_env(tmp_path, embed_provider="hash", semantics="off")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    runtime = build_runtime(load_config(home=tmp_path, env=env))
    runtime.service.define(
        owner="alice", scope="human", term="auth_flow", definition="login handshake"
    )
    runtime.close()

    state = tmp_path / "hooks"
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(json.dumps({"session_id": "s1", "cwd": str(tmp_path)})),
    )
    args = [
        "--owner",
        "alice",
        "--home",
        str(tmp_path),
        "--state-dir",
        str(state),
        "--no-detect-workspace",
    ]
    assert hooks._delta_main(args) == 0
    assert capsys.readouterr().out == ""

    runtime = build_runtime(load_config(home=tmp_path, env=env))
    runtime.service.define(
        owner="alice", scope="human", term="auth_flow", definition="login handshake with PKCE"
    )
    runtime.close()
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            json.dumps(
                {
                    "session_id": "s1",
                    "cwd": str(tmp_path),
                    "hook_event_name": "PreToolUse",
                }
            )
        ),
    )
    assert hooks._delta_main(args) == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert "auth_flow" in payload["hookSpecificOutput"]["additionalContext"]
    assert list(state.glob("delta-*.json"))


def test_delta_hook_truncation_does_not_lose_events(tmp_path, monkeypatch, capsys):
    env = make_env(tmp_path, embed_provider="hash", semantics="off")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    runtime = build_runtime(load_config(home=tmp_path, env=env))
    runtime.close()

    state = tmp_path / "hooks"
    args = [
        "--owner",
        "alice",
        "--home",
        str(tmp_path),
        "--state-dir",
        str(state),
        "--no-detect-workspace",
        "--max-events",
        "1",
    ]
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(json.dumps({"session_id": "s2", "cwd": str(tmp_path)})),
    )
    assert hooks._delta_main(args) == 0
    capsys.readouterr()

    runtime = build_runtime(load_config(home=tmp_path, env=env))
    runtime.service.define(
        owner="alice", scope="human", term="auth_flow", definition="login handshake"
    )
    runtime.service.define(
        owner="alice", scope="human", term="review", definition="a second set of eyes"
    )
    runtime.close()

    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            json.dumps(
                {
                    "session_id": "s2",
                    "cwd": str(tmp_path),
                    "hook_event_name": "UserPromptSubmit",
                }
            )
        ),
    )
    assert hooks._delta_main(args) == 0
    first = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "auth_flow" in first
    assert "review" not in first

    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            json.dumps(
                {
                    "session_id": "s2",
                    "cwd": str(tmp_path),
                    "hook_event_name": "UserPromptSubmit",
                }
            )
        ),
    )
    assert hooks._delta_main(args) == 0
    second = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "review" in second


def test_harvest_hook_is_quiet_without_a_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(json.dumps({"session_id": "s1", "cwd": str(tmp_path)})),
    )
    assert hooks._harvest_main(["--owner", "alice", "--model", ""]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
