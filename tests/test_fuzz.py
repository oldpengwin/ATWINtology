from __future__ import annotations

import pytest

pytest.importorskip("hypothesis")

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from atwintology.errors import ValidationError
from atwintology.tokenize import (
    content_tokens,
    has_control,
    normalize_surface,
    normalize_term,
    validate_observation_text,
)

FUZZ = settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


@given(st.text(max_size=512))
def test_normalize_surface_is_total_or_refuses(raw):
    if has_control(raw, allow_whitespace=True):
        with pytest.raises(ValueError):
            normalize_surface(raw)
        return
    assert isinstance(normalize_surface(raw), str)


@given(st.text(max_size=512))
def test_normalize_term_is_total_or_refuses(raw):
    try:
        value = normalize_term(raw)
    except ValueError:
        return
    assert value
    assert len(value) <= 80


@given(st.text(max_size=1000))
def test_content_tokens_is_total_or_refuses(raw):
    try:
        tokens = content_tokens(raw)
    except ValueError:
        assert has_control(raw, allow_whitespace=True)
        return
    assert all(isinstance(token.norm, str) for token in tokens)


@given(st.text(max_size=1000))
def test_validate_observation_text_is_total_or_refuses(raw):
    try:
        value = validate_observation_text(raw, 2000)
    except ValueError:
        return
    assert value


@given(st.text(max_size=500))
@FUZZ
def test_search_tolerates_hostile_queries(runtime, raw):
    runtime.service.define(owner="alice", term="rigorous", definition="thorough")
    try:
        result = runtime.retrieval.search("alice", query=raw, limit=5)
    except ValidationError:
        return
    assert isinstance(result, dict)
    assert isinstance(result.get("items"), list)


@given(st.text(max_size=2000))
@FUZZ
def test_ingest_tolerates_arbitrary_text(runtime, raw):
    try:
        result = runtime.service.ingest(owner="alice", text=raw)
    except ValidationError:
        return
    assert result["observation_id"] >= 1
