from __future__ import annotations

import pytest

from atwintology.errors import ValidationError


def _define(runtime, owner, term, definition, **kwargs):
    return runtime.service.define(
        owner=owner, term=term, definition=definition, **kwargs
    )


def test_translate_custom_terms_between_people(fake_runtime):
    alice = fake_runtime.service
    _define(fake_runtime, "alice", "gabagoo", "spawn twenty agents")
    _define(fake_runtime, "alice", "backlog", "work without a decision")
    _define(fake_runtime, "bob", "blorp", "spawn twenty agents")
    _define(fake_runtime, "bob", "backlog", "work without a decision")
    result = fake_runtime.translation.translate(
        "Use gabagoo with the backlog.",
        source_owner="alice",
        target_owner="bob",
    )
    assert result["output"] == "Use blorp with the backlog."
    assert result["concepts"]
    assert result["mappings"][0]["kind"] == "equivalent"
    assert result["mappings"][0]["score"] == 1.0
    assert not result["unmapped"]
    reverse = fake_runtime.translation.translate(
        "Use blorp with the backlog.",
        source_owner="bob",
        target_owner="alice",
    )
    assert reverse["output"] == "Use gabagoo with the backlog."
    assert reverse["mappings"][0]["kind"] == "equivalent"


def test_identity_wins_for_a_compatible_shared_word(fake_runtime):
    _define(fake_runtime, "alice", "review", "a second set of eyes")
    _define(fake_runtime, "bob", "review", "a second set of eyes")
    result = fake_runtime.translation.translate(
        "review", source_owner="alice", target_owner="bob"
    )
    assert result["output"] == "review"
    assert result["mappings"][0]["kind"] == "identity"
    assert result["mappings"][0]["target"] == "review"


def test_shared_word_with_different_meaning_is_not_identity(fake_runtime):
    _define(fake_runtime, "alice", "gabagoo", "spawn twenty agents")
    _define(fake_runtime, "bob", "gabagoo", "thorough")
    _define(fake_runtime, "bob", "blorp", "spawn twenty agents")
    result = fake_runtime.translation.translate(
        "gabagoo", source_owner="alice", target_owner="bob"
    )
    assert result["output"] == "blorp"
    assert result["mappings"][0]["kind"] == "equivalent"


def test_unmapped_term_is_preserved(fake_runtime):
    _define(fake_runtime, "alice", "gabagoo", "spawn twenty agents")
    _define(fake_runtime, "bob", "weather", "the state of the air")
    result = fake_runtime.translation.translate(
        "gabagoo", source_owner="alice", target_owner="bob"
    )
    assert result["output"] == "gabagoo"
    assert result["mappings"][0]["kind"] == "unmapped"
    assert result["unmapped"][0]["text"] == "gabagoo"


def test_multiword_and_case_are_preserved(fake_runtime):
    _define(fake_runtime, "alice", "second look", "a second set of eyes")
    _define(fake_runtime, "bob", "peer check", "a second set of eyes")
    _define(fake_runtime, "alice", "gabagoo", "spawn twenty agents")
    _define(fake_runtime, "bob", "Blorp", "spawn twenty agents")
    result = fake_runtime.translation.translate(
        "Send a second look.", source_owner="alice", target_owner="bob"
    )
    assert result["output"] == "Send a peer check."
    result = fake_runtime.translation.translate(
        "Gabagoo", source_owner="alice", target_owner="bob"
    )
    assert result["output"] == "Blorp"
    result = fake_runtime.translation.translate(
        "gabagoo", source_owner="alice", target_owner="bob"
    )
    assert result["output"] == "blorp"


def test_empty_source_and_target_are_explicit(fake_runtime):
    _define(fake_runtime, "alice", "gabagoo", "spawn twenty agents")
    empty_target = fake_runtime.translation.translate(
        "gabagoo", source_owner="alice", target_owner="nobody"
    )
    assert empty_target["output"] == "gabagoo"
    assert empty_target["reason"] == "target lexicon is empty"
    no_match = fake_runtime.translation.translate(
        "weather", source_owner="alice", target_owner="bob"
    )
    assert no_match["output"] == "weather"
    assert no_match["concepts"] == []


def test_translation_rejects_empty_and_oversized_text(fake_runtime):
    with pytest.raises(ValidationError):
        fake_runtime.translation.translate(
            "", source_owner="alice", target_owner="bob"
        )
    with pytest.raises(ValidationError):
        fake_runtime.translation.translate(
            "x" * 4001, source_owner="alice", target_owner="bob"
        )
