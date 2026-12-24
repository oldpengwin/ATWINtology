"""Current meanings are usable headless; approvals pin an optional baseline."""

from __future__ import annotations

import pytest

from conftest import make_runtime


def _case(tmp_path, governance):
    runtime = make_runtime(tmp_path, governance=governance)
    try:
        first = runtime.service.define(
            owner="alice", term="safe", definition="first meaning", mode="new"
        )
        approved = runtime.service.approve(
            owner="alice", sense_id=first["sense_id"]
        )
        assert approved["approved"] is True
        runtime.service.define(
            owner="alice",
            term="safe",
            definition="second meaning",
            mode="update",
            sense_id=first["sense_id"],
        )
        detail = runtime.retrieval.detail("alice", term="safe")
        sense = detail["senses"][0]
        item = runtime.retrieval.browse("alice", query="safe")["items"][0]
        node = runtime.retrieval.grid("alice")["nodes"][0]
        return detail["governance"], sense, item, node
    finally:
        runtime.close()


def test_current_governance_makes_the_newest_revision_effective(tmp_path):
    governance, sense, item, node = _case(tmp_path, "current")
    assert governance == "current"
    assert sense["definition"] == "second meaning"
    assert sense["approved_definition"] == "first meaning"
    assert sense["effective_definition"] == "second meaning"
    assert sense["effective_status"] == "current"
    assert item["effective_definition"] == "second meaning"
    assert item["effective_status"] == "current"
    assert node["effective_definition"] == "second meaning"


def test_steward_governance_keeps_the_approved_revision_effective(tmp_path):
    governance, sense, item, node = _case(tmp_path, "steward")
    assert governance == "steward"
    assert sense["definition"] == "second meaning"
    assert sense["approved_definition"] == "first meaning"
    assert sense["effective_definition"] == "first meaning"
    assert sense["effective_status"] == "approved"
    assert sense["approval_stale"] is True
    assert item["effective_definition"] == "first meaning"
    assert item["effective_status"] == "approved"
    assert node["effective_definition"] == "first meaning"


def test_current_governance_without_an_approval_is_not_called_a_proposal(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        runtime.service.define(
            owner="alice", term="rigorous", definition="thorough"
        )
        detail = runtime.retrieval.detail("alice", term="rigorous")
        sense = detail["senses"][0]
        assert sense["approved"] is False
        assert sense["effective_definition"] == "thorough"
        assert sense["effective_status"] == "current"
    finally:
        runtime.close()


def test_steward_governance_without_an_approval_is_a_proposal(tmp_path):
    runtime = make_runtime(tmp_path, governance="steward")
    try:
        runtime.service.define(
            owner="alice", term="rigorous", definition="thorough"
        )
        sense = runtime.retrieval.detail("alice", term="rigorous")["senses"][0]
        assert sense["effective_definition"] == "thorough"
        assert sense["effective_status"] == "proposal"
    finally:
        runtime.close()


def test_unknown_governance_mode_is_rejected(tmp_path):
    from atwintology.config import load_config
    from atwintology.errors import ConfigError

    with pytest.raises(ConfigError):
        load_config(
            home=tmp_path,
            env={"ATWINTOLOGY_HOME": str(tmp_path), "ATWINTOLOGY_GOVERNANCE": "other"},
        )
