"""Coverage-guided Atheris harness for the Unicode tokenizer surface.

Targets normalize_surface, normalize_term, tokenize, and content_tokens with
arbitrary Unicode, C0/C1 controls, bidi controls, combining marks, and emoji.
normalize_surface, tokenize and content_tokens may refuse a control character
with ValueError by contract; normalize_term may refuse any invalid term. Every
other exception is a finding.

Run on Linux (Atheris does not provide a Windows wheel):

    python fuzz/fuzz_tokenize.py -max_total_time=60
"""

from __future__ import annotations

import sys

import atheris

with atheris.instrument_imports(include=["atwintology"]):
    from atwintology.tokenize import (
        content_tokens,
        has_control,
        normalize_surface,
        normalize_term,
        tokenize,
    )

# Characters that are awkward for regex/Unicode handling and would otherwise
# take a long time to discover from random byte mutations alone.
_HOSTILE = "\x00\x01\x07\x1b\x7f\u0085\u200b\u202e\u2066\ufeff\u0301\u0663\u00b2\U0001f600"


def _inject_hostile(text: str, fdp: atheris.FuzzedDataProvider) -> str:
    index = fdp.ConsumeIntInRange(0, len(_HOSTILE) - 1)
    position = fdp.ConsumeIntInRange(0, len(text))
    return text[:position] + _HOSTILE[index] + text[position:]


def _check_text(text: str) -> None:
    try:
        surface = normalize_surface(text)
        if not isinstance(surface, str):
            raise AssertionError("normalize_surface must return text")

        tokens = tokenize(text)
        for token in tokens:
            if not 0 <= token.start < token.end <= len(text):
                raise AssertionError("token span is outside the input")
            if token.surface != normalize_surface(text[token.start : token.end]):
                raise AssertionError("token surface does not match its source span")
            if token.norm != token.surface.casefold():
                raise AssertionError("token norm is not the folded surface")

        content = content_tokens(text)
        if len(content) > len(tokens):
            raise AssertionError("content_tokens returned tokens that tokenize did not")
        for token in content:
            if not 2 <= len(token.norm) <= 64:
                raise AssertionError("content token length escaped its bounds")
    except ValueError:
        if has_control(text, allow_whitespace=True):
            return
        raise

    try:
        term = normalize_term(text)
    except ValueError:
        # normalize_term refuses rather than repairs; this is its contract.
        return
    if not term or len(term) > 80:
        raise AssertionError("normalize_term accepted an empty or oversized term")


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    length = fdp.ConsumeIntInRange(0, 1024)
    text = fdp.ConsumeUnicodeNoSurrogates(length)
    if fdp.ConsumeBool():
        text = _inject_hostile(text, fdp)
    _check_text(text)


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
