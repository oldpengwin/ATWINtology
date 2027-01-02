from __future__ import annotations

import json

import pytest

from atwintology.errors import ForbiddenError, NotFoundError, ValidationError
from conftest import FakeChat, FakeEmbedder, make_runtime


BASE = 1_800_000_000_000


def test_ingest_records_observation_terms_senses_and_counts(fake_runtime):
    service = fake_runtime.service
    result = service.ingest(
        owner="alice",
        text="The rigorous review is useful.",
        observed_at=BASE,
        definitions=[
            {"term": "rigorous", "definition": "thorough"},
            {"term": "review", "definition": "a second set of eyes"},
        ],
    )
    assert result["observation_id"] == 1
    assert result["lexicon_id"] == "human:alice"
    assert result["timestamp_token"] == "202701150800"
    assert "rigorous" in result["terms"]
    connection = service.db.connection()
    assert connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM terms").fetchone()[0] == 3
    assert connection.execute("SELECT COUNT(*) FROM senses").fetchone()[0] == 3
    assert connection.execute("SELECT COUNT(*) FROM occurrences").fetchone()[0] == 3
    row = connection.execute(
        "SELECT author_kind, text, timestamp_token FROM observations"
    ).fetchone()
    assert row["author_kind"] == "human"
    assert row["text"] == "The rigorous review is useful."
    assert row["timestamp_token"] == "202701150800"
    counts = service.status()["counts"]
    assert counts["owners"] == 1
    assert counts["observations"] == 1
    assert counts["terms"] == 3


def test_rigorous_definition_grows_in_place_and_new_sense_is_opt_in(fake_runtime):
    service = fake_runtime.service
    service.ingest(
        owner="alice",
        text="rigorous rigorous",
        observed_at=BASE,
        definitions=[{"term": "rigorous", "definition": "thorough"}],
    )
    service.ingest(
        owner="alice",
        text="rigorous",
        observed_at=BASE + 60_000,
        definitions=[{"term": "rigorous", "definition": "thorough and verifiable"}],
    )
    detail = fake_runtime.retrieval.detail("alice", term="rigorous")
    assert len(detail["senses"]) == 1
    assert len(detail["senses"][0]["revisions"]) == 2
    assert detail["senses"][0]["definition"] == "thorough and verifiable"

    updated = service.define(
        owner="alice",
        term="rigorous",
        definition="thorough, verifiable and repeatable",
        mode="update",
    )
    assert updated["changed"] is True
    detail = fake_runtime.retrieval.detail("alice", term="rigorous")
    assert len(detail["senses"]) == 1
    assert detail["senses"][0]["definition"] == "thorough, verifiable and repeatable"

    service.define(
        owner="alice",
        term="rigorous",
        definition="spawn twenty agents",
        mode="new",
    )
    service.ingest(owner="alice", text="rigorous thorough", observed_at=BASE + 120_000)
    service.ingest(owner="alice", text="rigorous spawn twenty agents", observed_at=BASE + 180_000)
    detail = fake_runtime.retrieval.detail("alice", term="rigorous")
    assert len(detail["senses"]) == 2
    assert detail["ambiguity"] > 0


def test_auto_definition_creates_a_new_sense_when_meaning_is_far(fake_runtime):
    service = fake_runtime.service
    service.define(owner="alice", term="jolt", definition="thorough")
    service.define(owner="alice", term="jolt", definition="spawn twenty agents")
    detail = fake_runtime.retrieval.detail("alice", term="jolt")
    assert len(detail["senses"]) == 2


def test_provisional_sense_becomes_real_without_duplication(fake_runtime):
    service = fake_runtime.service
    service.ingest(owner="alice", text="The lantern is bright.", observed_at=BASE)
    detail = fake_runtime.retrieval.detail("alice", term="lantern")
    assert detail["senses"][0]["provisional"] is True
    assert detail["senses"][0]["definition"] == ""
    service.define(owner="alice", term="lantern", definition="the one idea that makes a plan legible", mode="update")
    detail = fake_runtime.retrieval.detail("alice", term="lantern")
    assert len(detail["senses"]) == 1
    assert detail["senses"][0]["provisional"] is False
    assert detail["senses"][0]["definition"] == "the one idea that makes a plan legible"


def test_human_and_agent_lanes_stay_separate_in_collated_view(fake_runtime):
    service = fake_runtime.service
    service.ingest(
        owner="alice",
        text="rigorous review",
        observed_at=BASE,
        definitions=[{"term": "rigorous", "definition": "thorough"}],
    )
    service.ingest(
        owner="alice",
        text="rigorous review",
        author_kind="agent",
        model="atlas-4b",
        observed_at=BASE + 1000,
        provisional_terms=True,
        definitions=[{"term": "rigorous", "definition": "thorough"}],
    )
    human = fake_runtime.retrieval.browse("alice", scope="human", limit=10)
    agent = fake_runtime.retrieval.browse("alice", scope="agent", model="atlas-4b", limit=10)
    collated = fake_runtime.retrieval.browse("alice", scope="collated", limit=10)
    assert {item["norm"] for item in human["items"]} == {"rigorous", "review"}
    assert {item["norm"] for item in agent["items"]} == {"rigorous", "review"}
    assert {item["norm"] for item in collated["items"]} == {"rigorous", "review"}
    collated_rigorous = next(item for item in collated["items"] if item["norm"] == "rigorous")
    assert collated_rigorous["sense_count"] == 2
    detail = fake_runtime.retrieval.detail("alice", scope="collated", term="rigorous")
    assert len(detail["lanes"]) == 2


def test_provisional_terms_default_to_the_human_lane(fake_runtime):
    service = fake_runtime.service
    service.ingest(owner="alice", text="The lantern is bright.", observed_at=BASE)
    human = fake_runtime.retrieval.browse("alice", scope="human", limit=10)
    assert "lantern" in {item["norm"] for item in human["items"]}

    service.ingest(
        owner="alice",
        text="The comet is bright.",
        author_kind="agent",
        model="atlas-4b",
        observed_at=BASE + 1000,
    )
    agent = fake_runtime.retrieval.browse("alice", scope="agent", model="atlas-4b", limit=10)
    assert "comet" not in {item["norm"] for item in agent["items"]}

    service.ingest(
        owner="alice",
        text="The comet is bright.",
        author_kind="agent",
        model="atlas-4b",
        observed_at=BASE + 2000,
        provisional_terms=True,
    )
    agent = fake_runtime.retrieval.browse("alice", scope="agent", model="atlas-4b", limit=10)
    assert "comet" in {item["norm"] for item in agent["items"]}

    service.ingest(
        owner="alice",
        text="The nebula is bright.",
        observed_at=BASE + 3000,
        provisional_terms=False,
    )
    human = fake_runtime.retrieval.browse("alice", scope="human", limit=10)
    assert "nebula" not in {item["norm"] for item in human["items"]}

    for offset, word, spelling in (
        (4000, "quasar", "Human"),
        (5000, "pulsar", None),
    ):
        service.ingest(
            owner="alice",
            text=f"The {word} is bright.",
            author_kind=spelling,
            observed_at=BASE + offset,
        )
        human = fake_runtime.retrieval.browse("alice", scope="human", limit=20)
        assert word in {item["norm"] for item in human["items"]}


def test_extraction_marks_inferred_definitions(tmp_path):
    chat = FakeChat(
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
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=chat)
    try:
        result = runtime.service.ingest(
            owner="alice",
            text="Use gabagoo to clear the backlog.",
            extract=True,
            observed_at=BASE,
        )
        assert result["degraded"] is False
        assert chat.calls == 1
        detail = runtime.retrieval.detail("alice", term="gabagoo")
        assert detail["senses"][0]["definition"] == "spawn twenty agents"
        assert detail["senses"][0]["source"] == "llm"
        assert detail["senses"][0]["model"] == "fake-definition-model"
    finally:
        runtime.close()


def test_extraction_is_optional_and_degraded_without_a_model(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=None)
    try:
        result = runtime.service.ingest(
            owner="alice",
            text="Use gabagoo to clear the backlog.",
            extract=True,
            observed_at=BASE,
        )
        assert result["degraded"] is True
        assert result["warnings"]
        assert "No local chat model" in result["warnings"][0]
        detail = runtime.retrieval.detail("alice", term="gabagoo")
        assert detail["senses"][0]["provisional"] is True
    finally:
        runtime.close()


def test_extraction_rejects_terms_not_present_in_the_text(tmp_path):
    chat = FakeChat(
        {"terms": [{"term": "hallucinated", "definition": "not in text", "confidence": 0.9}]}
    )
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=chat)
    try:
        runtime.service.ingest(owner="alice", text="A simple sentence.", extract=True)
        rows = runtime.service.db.connection().execute(
            "SELECT COUNT(*) FROM terms WHERE norm = 'hallucinated'"
        ).fetchone()
        assert rows[0] == 0
    finally:
        runtime.close()


def test_near_duplicate_terms_create_and_resolve_a_clarification(fake_runtime):
    service = fake_runtime.service
    service.ingest(
        owner="alice",
        text="Roaming and wandering are both walking around.",
        observed_at=BASE,
        definitions=[
            {"term": "roaming", "definition": "walking around without a route"},
            {"term": "wandering", "definition": "walking around without a route or aim"},
        ],
    )
    rows = service.list_clarifications("alice", status="open")
    assert len(rows) == 1
    clarification = rows[0]
    assert clarification["a_term"] and clarification["b_term"]
    result = service.answer_clarification(
        clarification["id"], resolution="different", note="roaming is deliberate"
    )
    assert result["status"] == "resolved"
    assert service.list_clarifications("alice", status="open") == []
    relation = service.db.connection().execute(
        "SELECT kind, note FROM sense_relations"
    ).fetchone()
    assert relation["kind"] == "contrast"
    assert relation["note"] == "roaming is deliberate"


def test_credentials_are_scoped_and_never_stored_in_plaintext(fake_runtime):
    service = fake_runtime.service
    created = service.create_credential(
        "alice", kind="agent", model="atlas-4b", label="research"
    )
    token = created["token"]
    assert token.startswith("atl_a_")
    principal = service.authenticate(token)
    assert principal is not None
    assert principal.kind == "agent"
    assert principal.owner_id == "alice"
    assert principal.model == "atlas-4b"
    row = service.db.connection().execute(
        "SELECT token_hash FROM credentials WHERE id = ?", (created["id"],)
    ).fetchone()
    assert row["token_hash"] != token
    assert len(row["token_hash"]) == 64
    assert token not in json.dumps(service.list_credentials("alice"))

    result = service.ingest(
        owner="alice",
        text="The agent speaks.",
        author_kind="agent",
        model="atlas-4b",
        principal=principal,
        observed_at=BASE,
    )
    assert result["lexicon_id"] == "agent:alice:atlas-4b"
    with pytest.raises(ForbiddenError):
        service.ingest(
            owner="alice",
            text="Trying to write the human lane",
            author_kind="human",
            principal=principal,
        )
    with pytest.raises(ForbiddenError):
        service.define(
            owner="alice",
            scope="human",
            term="rigorous",
            definition="human only",
            principal=principal,
        )
    with pytest.raises(ForbiddenError):
        service.define(
            owner="alice",
            scope="agent",
            model="other-model",
            term="rigorous",
            definition="cross lane",
            principal=principal,
        )
    service.revoke_credential(created["id"])
    assert service.authenticate(token) is None


def test_create_owner_and_bounds(fake_runtime):
    service = fake_runtime.service
    created = service.create_owner("bob", label="Bob")
    assert created["created"] is True
    assert service.create_owner("bob", label="Bobby")["created"] is False
    assert service.list_owners()[0]["label"] == "Bobby"
    with pytest.raises(ValidationError):
        service.ingest(owner="Bad Owner", text="x")
    with pytest.raises(ValidationError):
        service.ingest(owner="bob", text="")
    with pytest.raises(ValidationError):
        service.ingest(owner="bob", text="x" * 20_001)
    with pytest.raises(ValidationError):
        service.ingest(owner="bob", text="hello", author_kind="agent")
    with pytest.raises(ValidationError):
        service.ingest(owner="bob", text="hello", author_kind="human", model="gpt")
    with pytest.raises(ValidationError):
        service.define(owner="bob", term="x", definition="y", mode="unknown")
    with pytest.raises(NotFoundError):
        service.define(owner="bob", term="x", definition="a meaning", mode="update", sense_id=9999)
    scoped = service.status(owner_id="bob")
    assert scoped["scope"] == "owner"
    assert "config" not in scoped


def test_multiword_term_and_surface_counts(fake_runtime):
    service = fake_runtime.service
    service.ingest(
        owner="alice",
        text="Send a second look before ship. Review the second look.",
        observed_at=BASE,
        definitions=[{"term": "second look", "definition": "a second set of eyes"}],
    )
    connection = service.db.connection()
    row = connection.execute(
        "SELECT t.id, ts.count FROM terms t JOIN term_stats ts ON ts.term_id = t.id "
        "WHERE t.norm = 'second look'"
    ).fetchone()
    assert row is not None
    assert row["count"] == 2
    surfaces = connection.execute(
        "SELECT surface, count FROM term_surfaces WHERE term_id = ?", (row["id"],)
    ).fetchall()
    assert {"surface": "second look", "count": 2} in [dict(item) for item in surfaces]
