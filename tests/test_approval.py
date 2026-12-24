from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from conftest import make_runtime

from atwintology.errors import (
    ForbiddenError,
    NotFoundError,
    ValidationError,
    ValidationFailedError,
)


def _seed(runtime) -> tuple[dict, dict]:
    human = runtime.service.define(
        owner="alice",
        scope="human",
        term="safe",
        definition="covered by tests, reversible, and no data loss",
    )
    agent = runtime.service.define(
        owner="alice",
        scope="agent",
        model="atlas",
        term="safe",
        definition="reversible only",
    )
    return human, agent


def _agent_principal(service, owner: str = "alice", model: str = "atlas"):
    created = service.create_credential(
        owner, kind="agent", model=model, label="approval test"
    )
    return service.authenticate(created["token"])


def _sense_of_kind(service, kind: str) -> int:
    row = service.db.connection().execute(
        "SELECT s.id FROM senses s JOIN terms t ON t.id = s.term_id "
        "JOIN lexicons l ON l.id = t.lexicon_id "
        "WHERE l.owner_id = 'alice' AND l.kind = ?",
        (kind,),
    ).fetchone()
    assert row is not None
    return int(row["id"])


def _add_conflict(service, human_sense: int, agent_sense: int) -> None:
    with service.db.transaction() as conn:
        for kind in ("equivalent", "contrast"):
            conn.execute(
                "INSERT INTO sense_relations "
                "(a_sense_id, b_sense_id, kind, note, created_at) "
                "VALUES (?, ?, ?, 'conflict for test', 1)",
                (human_sense, agent_sense, kind),
            )


def test_manual_human_definition_is_a_proposal_until_a_human_approves(runtime):
    human, agent = _seed(runtime)
    assert "approval" not in human
    assert "approval" not in agent
    detail = runtime.retrieval.detail("alice", scope="collated", term="safe")
    senses = {
        sense["id"]: sense for lane in detail["lanes"] for sense in lane["senses"]
    }
    assert senses[human["sense_id"]]["approved"] is False
    assert senses[human["sense_id"]]["approved_definition"] == ""
    assert senses[agent["sense_id"]]["approved"] is False
    assert runtime.service.list_approvals("alice") == []

    approved = runtime.service.approve(
        owner="alice", sense_id=human["sense_id"], note="this is the meaning we will use"
    )
    assert approved["approved"] is True
    assert approved["validation"]["conforms"] is True
    detail = runtime.retrieval.detail("alice", scope="human", term="safe")
    sense = detail["lanes"][0]["senses"][0]
    assert sense["approved"] is True
    assert sense["approval_stale"] is False
    assert (
        sense["approved_definition"]
        == "covered by tests, reversible, and no data loss"
    )
    approvals = runtime.service.list_approvals("alice")
    assert len(approvals) == 1
    assert approvals[0]["decision"] == "approve"
    assert approvals[0]["sense_id"] == human["sense_id"]
    assert approvals[0]["revision_id"] == approved["revision_id"]
    assert approvals[0]["validation_digest"]
    feed = runtime.service.language_updates(
        owner="alice", since=0, client_id="approval-test"
    )
    assert any(
        event["kind"] == "sense.approved"
        and event["payload"]["sense_id"] == human["sense_id"]
        for event in feed["events"]
    )


def test_steward_approval_binds_the_revision_and_later_agent_write_is_stale(runtime):
    _human, agent = _seed(runtime)
    approved = runtime.service.approve(
        owner="alice",
        sense_id=agent["sense_id"],
        note="the narrower meaning is the governed one",
    )
    assert approved["approved"] is True
    assert approved["validation"]["conforms"] is True
    assert approved["revision_id"] > 0
    idempotent = runtime.service.approve(owner="alice", sense_id=agent["sense_id"])
    assert idempotent.get("idempotent") is True
    assert (
        runtime.service.db.connection()
        .execute(
            "SELECT COUNT(*) FROM sense_approvals WHERE sense_id = ?",
            (agent["sense_id"],),
        )
        .fetchone()[0]
        == 1
    )
    validated = runtime.semantics.validate("alice")
    assert validated["conforms"] is True
    assert validated["owl"]["consistent"] is True
    detail = runtime.retrieval.detail(
        "alice", scope="agent", model="atlas", term="safe"
    )
    sense = detail["lanes"][0]["senses"][0]
    assert sense["approved"] is True
    assert sense["approved_definition"] == "reversible only"
    assert sense["approval_stale"] is False
    page = runtime.retrieval.browse(
        "alice", scope="agent", model="atlas", query="safe"
    )
    item = page["items"][0]
    assert item["approved"] is True
    assert item["approved_definition"] == "reversible only"
    assert item["approved_stale"] is False

    feed = runtime.service.language_updates(
        owner="alice", since=0, client_id="approval-test"
    )
    approval_events = [
        event for event in feed["events"] if event["kind"] == "sense.approved"
    ]
    agent_events = [
        event
        for event in approval_events
        if event["payload"].get("target_lexicon_id") == agent["lexicon_id"]
    ]
    assert agent_events
    assert agent_events[-1]["actor_kind"] == "human"
    assert agent_events[-1]["actor_model"] is None
    assert agent_events[-1]["lexicon_id"].startswith("human:")

    runtime.service.define(
        owner="alice",
        scope="agent",
        model="atlas",
        term="safe",
        definition="reversible and observable",
        mode="update",
        sense_id=agent["sense_id"],
    )
    detail = runtime.retrieval.detail(
        "alice", scope="agent", model="atlas", term="safe"
    )
    sense = detail["lanes"][0]["senses"][0]
    assert sense["approved"] is True
    assert sense["approval_stale"] is True
    assert sense["approved_definition"] == "reversible only"
    assert sense["definition"] == "reversible and observable"
    page = runtime.retrieval.browse(
        "alice", scope="agent", model="atlas", query="safe"
    )
    item = page["items"][0]
    assert item["approved"] is True
    assert item["approved_stale"] is True
    assert item["approved_definition"] == "reversible only"

    withdrawn = runtime.service.approve(
        owner="alice", sense_id=agent["sense_id"], withdraw=True, note="retracted"
    )
    assert withdrawn["withdrawn"] is True
    detail = runtime.retrieval.detail(
        "alice", scope="agent", model="atlas", term="safe"
    )
    sense = detail["lanes"][0]["senses"][0]
    assert sense["approved"] is False
    assert sense["approved_definition"] == ""
    history = runtime.service.list_approvals("alice", sense_id=agent["sense_id"])
    assert [row["decision"] for row in history] == ["withdraw", "approve"]
    assert history[0]["revision_id"] is None


def test_approval_can_roll_back_to_an_older_revision():
    runtime = make_runtime(Path(tempfile.mkdtemp(prefix="atw-approval-")))
    try:
        first = runtime.service.define(
            owner="alice",
            scope="human",
            term="safe",
            definition="first meaning",
            mode="new",
        )
        runtime.service.define(
            owner="alice",
            scope="human",
            term="safe",
            definition="second meaning",
            mode="update",
            sense_id=first["sense_id"],
        )
        revisions = runtime.service.db.connection().execute(
            "SELECT id FROM sense_revisions WHERE sense_id = ? ORDER BY id",
            (first["sense_id"],),
        ).fetchall()
        assert len(revisions) == 2
        first_revision = int(revisions[0]["id"])
        second_revision = int(revisions[1]["id"])
        approved_current = runtime.service.approve(
            owner="alice", sense_id=first["sense_id"]
        )
        assert approved_current["revision_id"] == second_revision
        approved = runtime.service.approve(
            owner="alice",
            sense_id=first["sense_id"],
            revision_id=first_revision,
            note="roll back to the first reading",
        )
        assert approved["revision_id"] == first_revision
        detail = runtime.retrieval.detail("alice", term="safe")
        sense = detail["lanes"][0]["senses"][0]
        assert sense["approved"] is True
        assert sense["approval_stale"] is True
        assert sense["approved_definition"] == "first meaning"
        assert sense["definition"] == "second meaning"
        assert sense["current_revision_id"] == second_revision
    finally:
        runtime.close()


def test_agent_and_foreign_human_credentials_cannot_approve(runtime):
    _seed(runtime)
    agent_sense = _sense_of_kind(runtime.service, "agent")
    agent_principal = _agent_principal(runtime.service)
    with pytest.raises(ForbiddenError):
        runtime.service.approve(
            owner="alice", sense_id=agent_sense, principal=agent_principal
        )
    bob_created = runtime.service.create_credential(
        "bob", kind="human", label="Bob steward"
    )
    bob = runtime.service.authenticate(bob_created["token"])
    with pytest.raises(ForbiddenError):
        runtime.service.approve(owner="alice", sense_id=agent_sense, principal=bob)
    alice_created = runtime.service.create_credential(
        "alice", kind="human", label="Alice steward"
    )
    alice_human = runtime.service.authenticate(alice_created["token"])
    result = runtime.service.approve(
        owner="alice", sense_id=agent_sense, principal=alice_human
    )
    assert result["approved"] is True
    assert result["approver"] == f"human:{alice_human.credential_id}"


def test_a_conflicting_manual_write_is_a_proposal_but_approval_refuses(runtime):
    human, agent = _seed(runtime)
    _add_conflict(runtime.service, human["sense_id"], agent["sense_id"])
    before = runtime.service.db.connection().execute(
        "SELECT definition, current_revision_id FROM senses WHERE id = ?",
        (human["sense_id"],),
    ).fetchone()
    revision_count = runtime.service.db.connection().execute(
        "SELECT COUNT(*) FROM sense_revisions WHERE sense_id = ?",
        (human["sense_id"],),
    ).fetchone()[0]
    approval_count = runtime.service.db.connection().execute(
        "SELECT COUNT(*) FROM sense_approvals"
    ).fetchone()[0]
    updated = runtime.service.define(
        owner="alice",
        scope="human",
        term="safe",
        definition="a third meaning with a broken neighbourhood",
        mode="update",
        sense_id=human["sense_id"],
    )
    assert "approval" not in updated
    after = runtime.service.db.connection().execute(
        "SELECT definition, current_revision_id FROM senses WHERE id = ?",
        (human["sense_id"],),
    ).fetchone()
    assert after["definition"] == "a third meaning with a broken neighbourhood"
    assert after["current_revision_id"] != before["current_revision_id"]
    assert (
        runtime.service.db.connection()
        .execute(
            "SELECT COUNT(*) FROM sense_revisions WHERE sense_id = ?",
            (human["sense_id"],),
        )
        .fetchone()[0]
        == revision_count + 1
    )
    with pytest.raises(ValidationFailedError) as exc:
        runtime.service.approve(owner="alice", sense_id=human["sense_id"])
    assert exc.value.report["conforms"] is False
    assert (
        runtime.service.db.connection()
        .execute("SELECT COUNT(*) FROM sense_approvals")
        .fetchone()[0]
        == approval_count
    )
    pointer = runtime.service.db.connection().execute(
        "SELECT approved_revision_id FROM senses WHERE id = ?",
        (human["sense_id"],),
    ).fetchone()[0]
    assert pointer is None


def test_provisional_sense_has_nothing_to_approve(runtime):
    runtime.service.ingest(
        owner="alice",
        text="quux appears in this observation",
        author_kind="human",
        author_name="Alice",
        role="user",
        source="chat",
    )
    row = runtime.service.db.connection().execute(
        "SELECT s.id, s.current_revision_id FROM senses s "
        "JOIN terms t ON t.id = s.term_id JOIN lexicons l ON l.id = t.lexicon_id "
        "WHERE l.owner_id = 'alice' AND t.norm = 'quux'"
    ).fetchone()
    assert row is not None
    assert row["current_revision_id"] is None
    with pytest.raises(ValidationError):
        runtime.service.approve(owner="alice", sense_id=int(row["id"]))


def test_approval_rejects_a_revision_from_another_sense(runtime):
    _human, agent = _seed(runtime)
    other = runtime.service.define(
        owner="alice",
        scope="human",
        term="other",
        definition="a different term",
    )
    other_revision = runtime.service.db.connection().execute(
        "SELECT current_revision_id FROM senses WHERE id = ?",
        (other["sense_id"],),
    ).fetchone()[0]
    with pytest.raises(NotFoundError):
        runtime.service.approve(
            owner="alice",
            sense_id=agent["sense_id"],
            revision_id=int(other_revision),
        )
