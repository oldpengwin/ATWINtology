"""Unicode-aware surface tokenization and term normalization.

A term is the normalized surface a person uses. A token is one surface span in
the original text. Keeping both is what makes casing, slang, and code
identifiers inspectable without turning them into separate dictionary entries.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

TOKEN_RE = re.compile(
    r"[^\W_](?:[\w'’\-+#]|\.[\w'’\-+#])*", re.UNICODE
)
SENTENCE_END_RE = re.compile(r"[.!?]+(?:\s+|$)", re.UNICODE)
ALLOWED_TERM_RE = re.compile(r"^[\w'’\-+#. ]+$", re.UNICODE)
LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)
WHITESPACE_RE = re.compile(r"\s+", re.UNICODE)

STOPWORDS = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "like",
        "me",
        "more",
        "most",
        "my",
        "myself",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "ourselves",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "with",
        "would",
        "you",
        "your",
        "yours",
        "yourself",
        "yourselves",
        "im",
        "ive",
        "id",
        "youre",
        "theyre",
        "thats",
        "whats",
        "dont",
        "cant",
        "wont",
        "didnt",
        "doesnt",
        "isnt",
        "wasnt",
        "arent",
        "werent",
        "havent",
        "hasnt",
        "hadnt",
        "couldnt",
        "shouldnt",
        "wouldnt",
        "don't",
        "can't",
        "won't",
        "didn't",
        "doesn't",
        "isn't",
        "wasn't",
        "aren't",
        "weren't",
        "haven't",
        "hasn't",
        "hadn't",
        "couldn't",
        "shouldn't",
        "wouldn't",
        "i'm",
        "i've",
        "i'll",
        "i'd",
        "you're",
        "you've",
        "you'll",
        "you'd",
        "we're",
        "we've",
        "we'll",
        "we'd",
        "they're",
        "they've",
        "they'll",
        "they'd",
        "he's",
        "she's",
        "it's",
        "that's",
        "there's",
        "what's",
        "who's",
        "let's",
    }
)


NEGATIONS = frozenset(
    {
        "not",
        "no",
        "never",
        "neither",
        "nor",
        "without",
        "none",
        "nobody",
        "nothing",
        "nowhere",
        "cannot",
        "can't",
        "won't",
        "don't",
        "doesn't",
        "didn't",
        "isn't",
        "aren't",
        "wasn't",
        "weren't",
        "haven't",
        "hasn't",
        "hadn't",
        "couldn't",
        "shouldn't",
        "wouldn't",
        "cant",
        "wont",
        "dont",
        "doesnt",
        "didnt",
        "isnt",
        "arent",
        "wasnt",
        "werent",
        "havent",
        "hasnt",
        "hadnt",
        "couldnt",
        "shouldnt",
        "wouldnt",
        "non",
    }
)


def is_negated(text: str) -> bool:
    for token in tokenize(text):
        if token.norm in NEGATIONS or token.norm.startswith("non-"):
            return True
    return False


def definitions_contradict(left: str, right: str) -> bool:
    if is_negated(left) != is_negated(right):
        return True
    left_tokens = {token.norm for token in content_tokens(left)}
    right_tokens = {token.norm for token in content_tokens(right)}
    for source, other in ((left_tokens, right_tokens), (right_tokens, left_tokens)):
        for token in source:
            for prefix in ("un", "non", "anti"):
                if (
                    token.startswith(prefix)
                    and len(token) >= len(prefix) + 3
                    and token[len(prefix) :] in other
                ):
                    return True
            if (
                token.endswith("less")
                and len(token) >= 7
                and token[:-4] in other
            ):
                return True
    return False


@dataclass(frozen=True)
class Token:
    surface: str
    norm: str
    start: int
    end: int


def has_control(value: str, *, allow_whitespace: bool = False) -> bool:
    """Unicode Cc includes C0, DEL and C1. Free text may allow tab/CR/LF."""
    for character in value:
        if allow_whitespace and character in "\n\r\t":
            continue
        if unicodedata.category(character) == "Cc":
            return True
    return False


def normalize_surface(text: str) -> str:
    if has_control(text, allow_whitespace=True):
        raise ValueError("text contains a control character")
    value = unicodedata.normalize("NFC", text).replace("’", "'")
    value = WHITESPACE_RE.sub(" ", value).strip()
    return value.strip("-'_ ")


def normalize_term(value: str) -> str:
    """Normalize an explicitly supplied term; refuse rather than repair."""
    if not isinstance(value, str):
        raise ValueError("term must be text")
    if has_control(value, allow_whitespace=True):
        raise ValueError("term contains a control character")
    cleaned = normalize_surface(value).casefold()
    cleaned = WHITESPACE_RE.sub(" ", cleaned)
    if not cleaned:
        raise ValueError("term is empty")
    if len(cleaned) > 80:
        raise ValueError("term is longer than 80 characters")
    if not LETTER_RE.search(cleaned):
        raise ValueError("term must contain a letter")
    if not ALLOWED_TERM_RE.fullmatch(cleaned):
        raise ValueError("term contains unsupported characters")
    return cleaned


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    for match in TOKEN_RE.finditer(text):
        surface = normalize_surface(match.group(0))
        if not surface:
            continue
        norm = surface.casefold()
        tokens.append(Token(surface=surface, norm=norm, start=match.start(), end=match.end()))
    return tokens


def content_tokens(text: str) -> list[Token]:
    return [
        token
        for token in tokenize(text)
        if token.norm not in STOPWORDS
        and len(token.norm) >= 2
        and len(token.norm) <= 64
        and LETTER_RE.search(token.norm)
        and not token.norm.isdigit()
    ]


def stem_hint(norm: str) -> str:
    """Conservative, display-only stem for grouping obvious variants.

    This deliberately does not claim to be a linguistic stemmer. It is a
    retrieval hint: exact normalized terms remain the primary identity.
    """
    value = norm.replace("'", "")
    if len(value) <= 3:
        return value
    if value.endswith("ies") and len(value) > 4:
        value = value[:-3] + "y"
    elif value.endswith("sses"):
        value = value[:-2]
    elif value.endswith("s") and not value.endswith(("ss", "us", "is")):
        value = value[:-1]
    for suffix in ("ingly", "edly", "ing", "ed", "ly", "ness", "ment"):
        if value.endswith(suffix) and len(value) - len(suffix) >= 3:
            value = value[: -len(suffix)]
            if len(value) > 2 and value[-1] == value[-2] and value[-1] not in "lsz":
                value = value[:-1]
            break
    if value.endswith("e") and len(value) > 4:
        value = value[:-1]
    return value


def sentence_context(text: str, start: int, end: int, *, limit: int = 360) -> str:
    """Return the sentence around a span, whitespace-normalized and bounded."""
    left = 0
    right = len(text)
    for boundary in SENTENCE_END_RE.finditer(text):
        if boundary.end() <= start:
            left = boundary.end()
        elif boundary.start() >= end:
            right = boundary.start() + len(boundary.group(0).rstrip())
            break
    context = WHITESPACE_RE.sub(" ", text[left:right]).strip()
    if len(context) <= limit:
        return context
    match_start = max(0, start - left)
    half = max(40, limit // 2)
    window_left = max(0, match_start - half)
    window = context[window_left : window_left + limit]
    if window_left:
        window = "…" + window[1:]
    if window_left + limit < len(context):
        window = window[:-1] + "…"
    return window.strip()


def validate_observation_text(text: str, max_chars: int) -> str:
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    if not text.strip():
        raise ValueError("text is empty")
    if len(text) > max_chars:
        raise ValueError(f"text is longer than {max_chars} characters")
    if has_control(text, allow_whitespace=True):
        raise ValueError("text contains a control character")
    return text
