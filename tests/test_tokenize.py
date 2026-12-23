from __future__ import annotations

import pytest

from atwintology.timeutil import iso_utc, minute_token, parse_timestamp
from atwintology.tokenize import (
    content_tokens,
    normalize_term,
    sentence_context,
    stem_hint,
    tokenize,
    validate_observation_text,
)


def test_content_tokens_keep_slang_and_code_identifiers():
    tokens = content_tokens(
        "Use gabagoo, then call timestamp_token. I don't think that works. "
        "It's 3D printing, GPT-4, C++."
    )
    assert [token.norm for token in tokens] == [
        "use",
        "gabagoo",
        "call",
        "timestamp_token",
        "think",
        "works",
        "3d",
        "printing",
        "gpt-4",
        "c++",
    ]


def test_tokenizer_handles_unicode_and_rtl():
    tokens = tokenize("Café — naïve — مرحبا — 你好")
    assert [token.surface for token in tokens] == ["Café", "naïve", "مرحبا", "你好"]


def test_stopwords_are_removed_from_content_but_not_tokens():
    assert [token.norm for token in content_tokens("the rigorous review")] == [
        "rigorous",
        "review",
    ]
    assert [token.norm for token in tokenize("the rigorous review")] == [
        "the",
        "rigorous",
        "review",
    ]


def test_normalize_term_is_strict_and_preserves_unicode():
    assert normalize_term("  RIGOROUS  ") == "rigorous"
    assert normalize_term("Café") == "café"
    assert normalize_term("snake_case") == "snake_case"
    assert normalize_term("two\nwords") == "two words"
    assert normalize_term("C++") == "c++"
    assert normalize_term("C#") == "c#"
    assert normalize_term("3D") == "3d"
    assert normalize_term("v2.1") == "v2.1"
    for bad in ("", "!!!", "a" * 81, "with/slash", "😀"):
        with pytest.raises(ValueError):
            normalize_term(bad)


def test_validate_observation_text_rejects_control_and_oversize():
    assert validate_observation_text("line one\nline two", 100) == "line one\nline two"
    with pytest.raises(ValueError):
        validate_observation_text("bad\x00text", 100)
    with pytest.raises(ValueError):
        validate_observation_text("bad\x07text", 100)
    with pytest.raises(ValueError):
        validate_observation_text("x" * 11, 10)


def test_sentence_context_is_bounded():
    text = "First sentence. The rigorous review is here. Last sentence."
    start = text.index("rigorous")
    context = sentence_context(text, start, start + len("rigorous"))
    assert "The rigorous review is here." in context
    assert len(context) <= 360


def test_stem_hint_groups_obvious_forms():
    assert stem_hint("reviews") == "review"
    assert stem_hint("reviewed") == "review"
    assert stem_hint("running") == "run"
    assert stem_hint("rigorous") == "rigorous"


def test_timestamp_parsing_and_rendering():
    fixed = parse_timestamp("2026-12-23T07:10:00Z")
    assert minute_token(fixed) == "202612230710"
    assert iso_utc(fixed) == "2026-12-23T07:10:00.000Z"
    assert parse_timestamp(fixed) == fixed
    with pytest.raises(Exception):
        parse_timestamp("not a time")
