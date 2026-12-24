"""Current mode cannot be thrashed indefinitely by two agents."""

from __future__ import annotations

import pytest

from atwintology.errors import TermContention
from conftest import make_runtime


def _contended(tmp_path):
    now = [1_000_000]
    runtime = make_runtime(
        tmp_path,
        clock=lambda: now[0],
        extra_env={
            "ATWINTOLOGY_CONTENTION_THRESHOLD": "2",
            "ATWINTOLOGY_CONTENTION_WINDOW": "3600",
            "ATWINTOLOGY_CONTENTION_COOLDOWN": "600",
        },
    )
    a = runtime.service.authenticate(
        runtime.service.create_credential(
            "alice", kind="agent", model="atlas-a", label="A"
        )["token"]
    )
    b = runtime.service.authenticate(
        runtime.service.create_credential(
            "alice", kind="agent", model="atlas-b", label="B"
        )["token"]
    )
    return runtime, now, a, b


def _define(runtime, principal, model, definition):
    return runtime.service.define(
        owner="alice",
        scope="agent",
        model=model,
        term="safe",
        definition=definition,
        principal=principal,
    )


def test_two_agents_are_stopped_from_thrashing_current_mode(tmp_path):
    runtime, now, a, b = _contended(tmp_path)
    try:
        _define(runtime, a, "atlas-a", "first")
        _define(runtime, b, "atlas-b", "second")
        with pytest.raises(TermContention) as blocked:
            _define(runtime, a, "atlas-a", "third")
        error = blocked.value
        assert error.term == "safe"
        assert error.retry_after_seconds > 0
        assert error.public()["code"] == "term_contention"
        assert error.public()["retry_after_seconds"] > 0

        now[0] += 601_000
        _define(runtime, a, "atlas-a", "fourth cooldown")
        with pytest.raises(TermContention):
            _define(runtime, a, "atlas-a", "fifth cooldown")
    finally:
        runtime.close()


def test_the_lead_lane_breaks_the_cooldown_and_clears_it(tmp_path):
    runtime, now, a, b = _contended(tmp_path)
    try:
        _define(runtime, a, "atlas-a", "first")
        _define(runtime, b, "atlas-b", "second")
        with pytest.raises(TermContention):
            _define(runtime, a, "atlas-a", "third")
        runtime.service.set_lead_model(owner="alice", model="atlas-b")
        assert runtime.service.lead_model("alice")["lead_model"] == "atlas-b"
        _define(runtime, b, "atlas-b", "lead resolution")
        _define(runtime, a, "atlas-a", "after lead")
        assert runtime.service.latest_handoff(owner="alice") is None
    finally:
        runtime.close()


def test_a_locked_term_also_blocks_agent_acts_and_validation_reports_it(tmp_path):
    runtime, now, a, b = _contended(tmp_path)
    try:
        _define(runtime, a, "atlas-a", "first")
        _define(runtime, b, "atlas-b", "second")
        update = runtime.service.language_updates(
            owner="alice", principal=a, client_id="contention-client"
        )
        runtime.service.language_ack(
            owner="alice",
            cursor=update["cursor"],
            principal=a,
            client_id="contention-client",
        )
        with pytest.raises(TermContention):
            runtime.service.language_act(
                owner="alice",
                term="safe",
                act="challenge",
                principal=a,
                client_id="contention-client",
            )
        checked = runtime.service.validate_language_act(
            owner="alice",
            term="safe",
            act="challenge",
            principal=a,
            client_id="contention-client",
        )
        assert checked["valid"] is False
        assert checked["issues"][0]["code"] == "term_contention"
    finally:
        runtime.close()
