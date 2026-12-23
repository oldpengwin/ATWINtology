from __future__ import annotations

import numpy as np
import pytest

from atwintology.errors import ValidationError
from atwintology.lexicon import LexiconService
from atwintology.providers import EmbeddingSpec
from conftest import FakeChat, FakeEmbedder, make_runtime


class ConstantEmbedder:
    """Every text lands on the same vector, so only semantic guards can split."""

    dim = 2

    @property
    def spec(self):
        return EmbeddingSpec("fake", "constant-2", self.dim)

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


def _define(runtime, owner, term, definition, **kwargs):
    return runtime.service.define(owner=owner, term=term, definition=definition, **kwargs)


def test_existing_multiword_term_receives_usage_without_a_new_definition(fake_runtime):
    _define(fake_runtime, "alice", "second look", "a further review")
    fake_runtime.service.ingest(
        owner="alice", text="Send a second look before ship."
    )
    detail = fake_runtime.retrieval.detail("alice", term="second look")
    assert detail["activity"]["total"] == 1
    assert any(item["raw"] == "second look" for item in detail["occurrences"])


def test_phrase_cache_sees_a_later_multiword_definition(fake_runtime):
    _define(fake_runtime, "alice", "second look", "a further review")
    fake_runtime.service.ingest(owner="alice", text="Send a second look before ship.")
    _define(fake_runtime, "alice", "third look", "a final review")
    fake_runtime.service.ingest(owner="alice", text="Send a third look before ship.")
    assert fake_runtime.retrieval.detail("alice", term="third look")["activity"]["total"] == 1


def test_negated_definition_is_not_merged_with_its_affirmative(tmp_path):
    runtime = make_runtime(tmp_path, embedder=ConstantEmbedder(), chat=FakeChat())
    try:
        _define(runtime, "alice", "safe", "safe to deploy")
        _define(runtime, "alice", "safe", "not safe to deploy")
        detail = runtime.retrieval.detail("alice", term="safe")
        assert len(detail["senses"]) == 2
    finally:
        runtime.close()


def test_morphological_negation_is_not_merged(tmp_path):
    runtime = make_runtime(tmp_path, embedder=ConstantEmbedder(), chat=FakeChat())
    try:
        _define(runtime, "alice", "safe", "safe to deploy")
        _define(runtime, "alice", "safe", "unsafe to deploy")
        detail = runtime.retrieval.detail("alice", term="safe")
        assert len(detail["senses"]) == 2
    finally:
        runtime.close()


def test_single_sense_assignment_abstains_on_unrelated_context(fake_runtime):
    _define(fake_runtime, "alice", "bank", "thorough")
    fake_runtime.service.ingest(owner="alice", text="walking bank")
    detail = fake_runtime.retrieval.detail("alice", term="bank")
    occurrence = next(item for item in detail["occurrences"] if item["raw"].lower() == "bank")
    assert occurrence["assigned_by"] == "abstain"
    assert occurrence["sense_id"] is None
    assert detail["senses"][0]["usage_count"] == 0


def test_search_returns_the_matched_sense_not_the_usage_dominant_one(fake_runtime):
    _define(fake_runtime, "alice", "bank", "thorough")
    _define(fake_runtime, "alice", "bank", "walking", mode="new")
    with fake_runtime.service.db.transaction():
        fake_runtime.service.db.connection().execute(
            "UPDATE senses SET usage_count = 5 WHERE definition = 'thorough'"
        )
    result = fake_runtime.retrieval.search("alice", query="walking", limit=5)
    assert result["items"]
    assert result["items"][0]["definition"] == "walking"


def test_search_read_path_does_not_write_the_embedding_cache(fake_runtime):
    _define(fake_runtime, "alice", "bank", "thorough")
    fake_runtime.service.ingest(owner="alice", text="thorough bank")
    connection = fake_runtime.service.db.connection()
    before = connection.execute("SELECT COUNT(*) FROM embedding_cache").fetchone()[0]
    fake_runtime.retrieval.search(
        "alice", query="a fresh read-only search query", limit=5
    )
    after = connection.execute("SELECT COUNT(*) FROM embedding_cache").fetchone()[0]
    assert after == before


def test_search_has_a_score_floor(fake_runtime):
    _define(fake_runtime, "alice", "bank", "thorough")
    _define(fake_runtime, "alice", "bank", "walking", mode="new")
    result = fake_runtime.retrieval.search("alice", query="weather", limit=5)
    assert result["total"] == 0


def test_translation_prefers_a_perfect_equivalent_over_a_borderline_identity(fake_runtime):
    _define(fake_runtime, "alice", "gabagoo", "spawn twenty agents")
    _define(fake_runtime, "bob", "gabagoo", "spawn walking")
    _define(fake_runtime, "bob", "blorp", "spawn twenty agents")
    result = fake_runtime.translation.translate(
        "gabagoo",
        source_owner="alice",
        target_owner="bob",
    )
    mapping = result["mappings"][0]
    assert mapping["target"] == "blorp"
    assert mapping["kind"] == "equivalent"


def _sense_id(runtime, owner, term):
    return int(
        runtime.service.db.connection().execute(
            "SELECT s.id FROM senses s JOIN terms t ON t.id = s.term_id "
            "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = ? "
            "AND t.norm = ? ORDER BY s.id LIMIT 1",
            (owner, term),
        ).fetchone()[0]
    )


def _link_senses(runtime, a, b, kind):
    with runtime.service.db.transaction():
        runtime.service.db.connection().execute(
            "INSERT OR IGNORE INTO sense_relations "
            "(a_sense_id, b_sense_id, kind, note, created_at) VALUES (?, ?, ?, ?, 1)",
            (min(a, b), max(a, b), kind, "test relation"),
        )


def test_same_relation_drives_translation(fake_runtime):
    _define(fake_runtime, "alice", "gabagoo", "spawn twenty agents")
    _define(fake_runtime, "bob", "blorp", "walking")
    source = _sense_id(fake_runtime, "alice", "gabagoo")
    target = _sense_id(fake_runtime, "bob", "blorp")
    _link_senses(fake_runtime, source, target, "equivalent")
    result = fake_runtime.translation.translate(
        "gabagoo", source_owner="alice", target_owner="bob"
    )
    mapping = result["mappings"][0]
    assert mapping["target"] == "blorp"
    assert mapping["relation"] == "equivalent"


def test_contrast_relation_blocks_translation(fake_runtime):
    _define(fake_runtime, "alice", "gabagoo", "spawn twenty agents")
    _define(fake_runtime, "bob", "blorp", "spawn twenty agents")
    source = _sense_id(fake_runtime, "alice", "gabagoo")
    target = _sense_id(fake_runtime, "bob", "blorp")
    _link_senses(fake_runtime, source, target, "contrast")
    result = fake_runtime.translation.translate(
        "gabagoo", source_owner="alice", target_owner="bob"
    )
    mapping = result["mappings"][0]
    assert mapping["kind"] == "unmapped"


def test_clarification_reopens_after_a_definition_revision(fake_runtime):
    _define(fake_runtime, "alice", "roaming", "walking")
    _define(fake_runtime, "alice", "wandering", "walking")
    clarifications = fake_runtime.service.list_clarifications("alice")
    assert clarifications
    fake_runtime.service.answer_clarification(
        clarifications[0]["id"], resolution="different"
    )
    with fake_runtime.service.db.transaction():
        fake_runtime.service.db.connection().execute(
            "UPDATE clarifications SET resolved_at = resolved_at - 2000"
        )
        fake_runtime.service.db.connection().execute(
            "UPDATE sense_relations SET created_at = created_at - 2000"
        )
    _define(fake_runtime, "alice", "roaming", "walking carefully")
    reopened = fake_runtime.service.list_clarifications("alice")
    assert any(item["id"] != clarifications[0]["id"] for item in reopened)


def test_same_definition_still_records_provenance_changes(fake_runtime):
    _define(
        fake_runtime,
        "alice",
        "x",
        "a meaning",
        source="manual",
        confidence=0.9,
    )
    first = fake_runtime.retrieval.detail("alice", term="x")["senses"][0]
    result = _define(
        fake_runtime,
        "alice",
        "x",
        "a meaning",
        source="import",
        confidence=0.1,
        mode="update",
    )
    assert result["changed"] is True
    second = fake_runtime.retrieval.detail("alice", term="x")["senses"][0]
    assert second["confidence"] == 0.1
    assert second["source"] == "import"
    assert len(second["revisions"]) == len(first["revisions"]) + 1


def test_clarification_cap_is_per_owner(monkeypatch, fake_runtime):
    monkeypatch.setattr("atwintology.lexicon.MAX_OPEN_CLARIFICATIONS", 2)
    for index in range(2):
        _define(fake_runtime, "bob", f"bob-{index}", "a shared meaning")
    _define(fake_runtime, "bob", "bob-final", "a shared meaning")
    before = fake_runtime.service.db.connection().execute(
        "SELECT COUNT(*) FROM clarifications WHERE owner_id = 'alice'"
    ).fetchone()[0]
    _define(fake_runtime, "alice", "alpha", "a shared meaning")
    _define(fake_runtime, "alice", "beta", "a shared meaning")
    after = fake_runtime.service.db.connection().execute(
        "SELECT COUNT(*) FROM clarifications WHERE owner_id = 'alice'"
    ).fetchone()[0]
    assert before == 0
    assert after >= 1


def test_clarification_cache_sees_an_external_writer(fake_runtime):
    first = fake_runtime.service
    _define(fake_runtime, "alice", "alpha", "a shared meaning")
    _define(fake_runtime, "alice", "beta", "a shared meaning")
    second = LexiconService(
        fake_runtime.config,
        embedder=FakeEmbedder(),
        chat=FakeChat(),
    )
    try:
        second.define(owner="alice", term="gamma", definition="a shared meaning")
    finally:
        second.db.close()
    _define(fake_runtime, "alice", "delta", "a shared meaning")
    rows = first.db.connection().execute(
        "SELECT c.a_sense_id, c.b_sense_id FROM clarifications c "
        "JOIN senses a ON a.id = c.a_sense_id JOIN terms ta ON ta.id = a.term_id "
        "JOIN senses b ON b.id = c.b_sense_id JOIN terms tb ON tb.id = b.term_id "
        "WHERE c.owner_id = 'alice' AND ("
        "(ta.norm = 'delta' AND tb.norm IN ('alpha', 'beta', 'gamma')) OR "
        "(tb.norm = 'delta' AND ta.norm IN ('alpha', 'beta', 'gamma')))"
    ).fetchall()
    assert rows, "the cache did not notice the externally inserted sense"


def test_observation_with_too_many_distinct_terms_is_refused(fake_runtime):
    text = " ".join(f"word{index}" for index in range(600))
    with pytest.raises(ValidationError):
        fake_runtime.service.ingest(owner="alice", text=text)
    assert fake_runtime.service.db.connection().execute(
        "SELECT COUNT(*) FROM observations WHERE owner_id = 'alice'"
    ).fetchone()[0] == 0


def test_sense_confidence_is_recalibrated_by_evidence(fake_runtime):
    _define(fake_runtime, "alice", "rigorous", "thorough", confidence=0.9)
    before = fake_runtime.retrieval.detail("alice", term="rigorous")["senses"][0]
    for minute in range(5):
        fake_runtime.service.ingest(
            owner="alice",
            text="thorough rigorous",
            observed_at=1_800_000_000_000 + minute * 60_000,
        )
    after = fake_runtime.retrieval.detail("alice", term="rigorous")["senses"][0]
    assert "measured_confidence" in before
    assert "measured_confidence" in after
    assert after["measured_confidence"] != before["measured_confidence"]
    assert 0.0 <= after["measured_confidence"] <= 1.0
