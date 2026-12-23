"""Transparent lexical translation between two resolved lexicons."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

from .errors import ValidationError
from .lexicon import LexiconService, LexiconView, _validate_model
from .retrieval import RetrievalService
from .tokenize import normalize_surface, tokenize

MAX_TRANSLATION_CHARS = 4_000
MAX_NGRAM = 6


@dataclass
class _SourceMatch:
    start: int
    end: int
    source: str
    norm: str
    row: sqlite3.Row
    score: float


class TranslationService:
    def __init__(
        self,
        service: LexiconService,
        retrieval: RetrievalService,
    ) -> None:
        self.service = service
        self.retrieval = retrieval
        self.db = service.db
        self.config = service.config
        self.models = service.models
        self.index = retrieval.index

    def translate(
        self,
        text: str,
        *,
        source_owner: Any,
        target_owner: Any,
        source_scope: str = "human",
        target_scope: str = "human",
        source_model: str | None = None,
        target_model: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(text, str) or not text.strip():
            raise ValidationError("text is empty")
        if len(text) > MAX_TRANSLATION_CHARS:
            raise ValidationError(
                f"translation input is longer than {MAX_TRANSLATION_CHARS} characters"
            )
        source_view = self.service.resolve_view(source_owner, source_scope, source_model)
        target_view = self.service.resolve_view(target_owner, target_scope, target_model)
        if not source_view.ids:
            return self._empty_result(text, source_view, target_view)
        if not target_view.ids:
            return self._empty_result(text, source_view, target_view, "target lexicon is empty")
        context = self.models.embed([text], kind="context", write_cache=False)[0]
        matches = self._source_matches(text, source_view, context)
        if not matches:
            return self._empty_result(
                text, source_view, target_view, "no source terms matched"
            )
        target_exact = self._exact_targets(target_view, {item.norm for item in matches})
        mappings: list[dict[str, Any]] = []
        replacements: list[tuple[int, int, str]] = []
        for match in matches:
            chosen = self._choose_target(match, target_view, target_exact, context)
            source_span = text[match.start:match.end]
            if chosen is None:
                mappings.append(
                    {
                        "start": match.start,
                        "end": match.end,
                        "source": source_span,
                        "target": source_span,
                        "source_norm": match.norm,
                        "source_definition": str(match.row["definition"]),
                        "target_definition": "",
                        "source_lexicon_id": str(match.row["lexicon_id"]),
                        "target_lexicon_id": None,
                        "source_sense_id": int(match.row["sense_id"]),
                        "target_sense_id": None,
                        "score": match.score,
                        "kind": "unmapped",
                        "alternatives": [],
                    }
                )
                continue
            target_display = _match_case(str(chosen["display"]), source_span)
            mappings.append(
                {
                    "start": match.start,
                    "end": match.end,
                    "source": source_span,
                    "target": target_display,
                    "source_norm": match.norm,
                    "source_definition": str(match.row["definition"]),
                    "target_definition": str(chosen["definition"]),
                    "source_lexicon_id": str(match.row["lexicon_id"]),
                    "target_lexicon_id": str(chosen["lexicon_id"]),
                    "target_norm": str(chosen["norm"]),
                    "source_sense_id": int(match.row["sense_id"]),
                    "target_sense_id": int(chosen["id"]),
                    "score": round(float(chosen["score"]), 4),
                    "kind": "identity" if chosen["identity"] else "equivalent",
                    "relation": chosen.get("relation"),
                    "alternatives": chosen["alternatives"],
                }
            )
            if str(chosen["display"]) != source_span:
                replacements.append((match.start, match.end, target_display))
        output = _apply_replacements(text, replacements)
        return {
            "source": {
                "owner_id": source_view.owner_id,
                "scope": source_view.scope,
                "model": source_view.model,
                "lexicons": [_ref(ref) for ref in source_view.lexicons],
            },
            "target": {
                "owner_id": target_view.owner_id,
                "scope": target_view.scope,
                "model": target_view.model,
                "lexicons": [_ref(ref) for ref in target_view.lexicons],
            },
            "input": text,
            "output": output,
            "concepts": [
                {
                    "source": text[match.start:match.end],
                    "norm": match.norm,
                    "definition": str(match.row["definition"]),
                    "lexicon_id": str(match.row["lexicon_id"]),
                    "sense_id": int(match.row["sense_id"]),
                    "score": match.score,
                }
                for match in matches
            ],
            "mappings": mappings,
            "unmapped": [
                {"text": item["source"], "start": item["start"], "end": item["end"]}
                for item in mappings
                if item["kind"] == "unmapped"
            ],
        }

    def _empty_result(
        self,
        text: str,
        source_view: LexiconView,
        target_view: LexiconView,
        reason: str | None = None,
    ) -> dict[str, Any]:
        return {
            "source": {
                "owner_id": source_view.owner_id,
                "scope": source_view.scope,
                "model": source_view.model,
                "lexicons": [_ref(ref) for ref in source_view.lexicons],
            },
            "target": {
                "owner_id": target_view.owner_id,
                "scope": target_view.scope,
                "model": target_view.model,
                "lexicons": [_ref(ref) for ref in target_view.lexicons],
            },
            "input": text,
            "output": text,
            "concepts": [],
            "mappings": [],
            "unmapped": [],
            "reason": reason,
        }

    # -- source span matching ---------------------------------------------------

    def _source_matches(
        self,
        text: str,
        view: LexiconView,
        context: Sequence[float],
    ) -> list[_SourceMatch]:
        tokens = tokenize(text)
        if not tokens:
            return []
        max_ngram = self._max_phrase_length(view)
        candidates = _ngram_set(tokens, max_ngram)
        rows = _source_rows(self.db.connection(), view, candidates)
        if not rows:
            return []
        by_norm: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            by_norm.setdefault(str(row["norm"]), []).append(row)
        matches: list[_SourceMatch] = []
        context_array = np.asarray(context, dtype=np.float32)
        index = 0
        while index < len(tokens):
            chosen: tuple[int, str, list[sqlite3.Row]] | None = None
            for width in range(min(max_ngram, len(tokens) - index), 0, -1):
                norm = " ".join(token.norm for token in tokens[index:index + width])
                if norm in by_norm:
                    chosen = (width, norm, by_norm[norm])
                    break
            if chosen is None:
                index += 1
                continue
            width, norm, entries = chosen
            start = tokens[index].start
            end = tokens[index + width - 1].end
            best = _best_source_sense(entries, context_array, view.weights)
            if best is not None:
                row, score = best
                matches.append(
                    _SourceMatch(
                        start=start,
                        end=end,
                        source=text[start:end],
                        norm=norm,
                        row=row,
                        score=round(score, 4),
                    )
                )
            index += width
        return matches

    def _max_phrase_length(self, view: LexiconView) -> int:
        longest = 1
        for chunk in _chunks(view.ids, 300):
            placeholders = ",".join("?" for _ in chunk)
            row = self.db.connection().execute(
                "SELECT MAX(LENGTH(norm) - LENGTH(REPLACE(norm, ' ', '')) + 1) AS n "
                f"FROM terms WHERE lexicon_id IN ({placeholders})",
                chunk,
            ).fetchone()
            if row is not None and row["n"]:
                longest = max(longest, int(row["n"]))
        return max(1, min(longest, MAX_NGRAM))

    def _exact_targets(
        self, view: LexiconView, norms: set[str]
    ) -> dict[str, list[sqlite3.Row]]:
        if not norms:
            return {}
        result: dict[str, list[sqlite3.Row]] = {}
        for chunk in _chunks(list(norms), 200):
            for lexicon_chunk in _chunks(view.ids, 200):
                norm_placeholders = ",".join("?" for _ in chunk)
                lex_placeholders = ",".join("?" for _ in lexicon_chunk)
                rows = self.db.connection().execute(
                    "SELECT t.id AS term_id, t.norm, t.display, t.lexicon_id, "
                    "t.lexicon_id AS target_lexicon_id, s.id, s.definition, s.source, "
                    "s.confidence, s.usage_count, s.definition_vector "
                    "FROM terms t JOIN senses s ON s.term_id = t.id "
                    f"WHERE t.norm IN ({norm_placeholders}) AND t.lexicon_id IN ({lex_placeholders})",
                    (*chunk, *lexicon_chunk),
                ).fetchall()
                for row in rows:
                    result.setdefault(str(row["norm"]), []).append(row)
        return result

    def _exact_target_candidates(
        self,
        norm: str,
        rows: Sequence[sqlite3.Row],
        view: LexiconView,
        source_vector: np.ndarray,
        context: Sequence[float],
    ) -> list[dict[str, Any]]:
        candidates = []
        for row in rows:
            if str(row["source"]) == "surface" or not str(row["definition"]).strip():
                continue
            candidates.append(
                {
                    "id": int(row["id"]),
                    "term_id": int(row["term_id"]),
                    "norm": str(row["norm"]),
                    "display": str(row["display"]),
                    "lexicon_id": str(row["lexicon_id"]),
                    "definition": str(row["definition"]),
                    "source": str(row["source"]),
                    "confidence": float(row["confidence"]),
                    "usage_count": int(row["usage_count"]),
                    "weight": view.weights.get(str(row["lexicon_id"]), 1.0),
                    "score": _translation_score(
                        source_vector,
                        context,
                        np.frombuffer(row["definition_vector"], dtype=np.float32),
                    ),
                    "identity": True,
                }
            )
        return candidates

    def _choose_target(
        self,
        match: _SourceMatch,
        target_view: LexiconView,
        exact: dict[str, Sequence[sqlite3.Row]],
        context: Sequence[float],
    ) -> dict[str, Any] | None:
        source_vector = np.frombuffer(match.row["definition_vector"], dtype=np.float32)
        context_array = np.asarray(context, dtype=np.float32)
        if context_array.size != source_vector.size:
            context_array = source_vector
        query = 0.85 * source_vector + 0.15 * context_array
        query_norm = float(np.linalg.norm(query))
        if query_norm > 0:
            query = query / query_norm
        raw_hits = self.index.search(
            query,
            target_view.ids,
            target_view.weights,
            limit=32,
        )
        hit_by_sense = {int(hit["sense_id"]): hit for hit in raw_hits}
        rows = _target_sense_rows(self.db.connection(), list(hit_by_sense))
        candidates: list[dict[str, Any]] = []
        seen_senses: set[int] = set()
        for row in rows:
            sense_id = int(row["id"])
            if sense_id in seen_senses:
                continue
            seen_senses.add(sense_id)
            if str(row["source"]) == "surface" or not str(row["definition"]).strip():
                continue
            score = _translation_score(
                source_vector,
                context_array,
                np.frombuffer(row["definition_vector"], dtype=np.float32),
            )
            candidates.append(
                {
                    "id": sense_id,
                    "term_id": int(row["term_id"]),
                    "norm": str(row["norm"]),
                    "display": str(row["display"]),
                    "lexicon_id": str(row["lexicon_id"]),
                    "definition": str(row["definition"]),
                    "source": str(row["source"]),
                    "confidence": float(row["confidence"]),
                    "usage_count": int(row["usage_count"]),
                    "weight": target_view.weights.get(str(row["lexicon_id"]), 1.0),
                    "score": score,
                    "identity": str(row["norm"]) == match.norm,
                }
            )
        exact_norms = exact.get(match.norm) or []
        exact_candidates = self._exact_target_candidates(
            match.norm, exact_norms, target_view, source_vector, context_array
        )
        # The face value of a shared word has priority when its meaning is
        # compatible; otherwise the nearest distinct expression wins.
        for candidate in exact_candidates:
            if candidate["id"] in seen_senses:
                for item in candidates:
                    if item["id"] == candidate["id"]:
                        item["identity"] = True
                continue
            candidate["identity"] = True
            candidates.append(candidate)
            seen_senses.add(candidate["id"])
        source_sense_id = int(match.row["sense_id"])
        relations = _sense_relations(self.db.connection(), source_sense_id)
        for candidate in candidates:
            relation = relations.get(int(candidate["id"]))
            candidate["relation"] = relation
            if relation == "contrast":
                candidate["blocked"] = True
            elif relation == "equivalent":
                candidate["score"] = max(float(candidate["score"]), 1.0)
        accepted = [
            candidate
            for candidate in candidates
            if not candidate.get("blocked")
            and candidate["score"] >= self.config.translation_min
        ]
        if not accepted:
            return None
        best = max(
            accepted,
            key=lambda item: (
                item["score"],
                item["weight"],
                item["usage_count"],
                -item["id"],
            ),
        )
        identity = next(
            (
                candidate
                for candidate in accepted
                if candidate["identity"]
                and candidate["score"] >= best["score"] - 0.02
            ),
            None,
        )
        chosen = identity or best
        chosen = dict(chosen)
        alternatives = sorted(
            (
                {
                    "term": item["display"],
                    "norm": item["norm"],
                    "lexicon_id": item["lexicon_id"],
                    "score": round(float(item["score"]), 4),
                }
                for item in candidates
                if item["id"] != chosen["id"] and not item.get("blocked")
            ),
            key=lambda item: -item["score"],
        )[:3]
        chosen["alternatives"] = alternatives
        return chosen


def _chunks(values: Sequence[Any], size: int = 300) -> list[Sequence[Any]]:
    return [values[start:start + size] for start in range(0, len(values), size)]


def _ref(ref: Any) -> dict[str, Any]:
    return {
        "id": ref.id,
        "owner_id": ref.owner_id,
        "kind": ref.kind,
        "model": ref.model,
        "label": ref.label,
        "weight": ref.weight,
    }


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denominator == 0.0:
        return 0.0
    return float(np.dot(a, b) / denominator)


def _translation_score(
    source: np.ndarray, context: np.ndarray, target: np.ndarray
) -> float:
    definition_score = _cosine(source, target)
    context_score = _cosine(context, target) if context.size == target.size else 0.0
    return 0.85 * definition_score + 0.15 * context_score


def _sense_relations(
    conn: sqlite3.Connection, source_sense_id: int
) -> dict[int, str]:
    rows = conn.execute(
        "SELECT a_sense_id, b_sense_id, kind FROM sense_relations "
        "WHERE a_sense_id = ? OR b_sense_id = ? ORDER BY created_at DESC, id DESC",
        (source_sense_id, source_sense_id),
    ).fetchall()
    result: dict[int, str] = {}
    for row in rows:
        other = (
            int(row["b_sense_id"])
            if int(row["a_sense_id"]) == source_sense_id
            else int(row["a_sense_id"])
        )
        result.setdefault(other, str(row["kind"]))
    return result


def _ngram_set(tokens: Sequence[Any], max_ngram: int) -> set[str]:
    result: set[str] = set()
    for start in range(len(tokens)):
        for width in range(1, min(max_ngram, len(tokens) - start) + 1):
            result.add(" ".join(token.norm for token in tokens[start:start + width]))
    return result


def _source_rows(
    conn: sqlite3.Connection, view: LexiconView, norms: set[str]
) -> list[sqlite3.Row]:
    rows: list[sqlite3.Row] = []
    for lexicon_chunk in _chunks(view.ids, 200):
        lex_placeholders = ",".join("?" for _ in lexicon_chunk)
        for norm_chunk in _chunks(list(norms), 200):
            norm_placeholders = ",".join("?" for _ in norm_chunk)
            found = conn.execute(
                "SELECT t.id AS term_id, t.norm, t.display, t.lexicon_id, "
                "l.kind AS lexicon_kind, l.model, s.id AS sense_id, s.definition, "
                "s.source, s.confidence, s.usage_count, s.definition_vector, "
                "s.context_vector, s.context_count "
                "FROM terms t JOIN lexicons l ON l.id = t.lexicon_id "
                "JOIN senses s ON s.term_id = t.id "
                f"WHERE t.lexicon_id IN ({lex_placeholders}) "
                f"AND t.norm IN ({norm_placeholders}) AND s.source != 'surface'",
                (*lexicon_chunk, *norm_chunk),
            ).fetchall()
            rows.extend(found)
    return rows


def _best_source_sense(
    entries: Sequence[sqlite3.Row],
    context: np.ndarray,
    weights: dict[str, float],
) -> tuple[sqlite3.Row, float] | None:
    best: tuple[float, float, int, sqlite3.Row] | None = None
    for row in entries:
        if str(row["source"]) == "surface" or not str(row["definition"]).strip():
            continue
        definition_vector = np.frombuffer(row["definition_vector"], dtype=np.float32)
        definition_score = _cosine(context, definition_vector)
        if row["context_vector"] is not None and int(row["context_count"] or 0) > 0:
            context_score = _cosine(
                context, np.frombuffer(row["context_vector"], dtype=np.float32)
            )
            score = 0.75 * context_score + 0.25 * definition_score
        else:
            score = definition_score
        candidate = (
            score,
            float(weights.get(str(row["lexicon_id"]), 1.0)),
            int(row["usage_count"] or 0),
            row,
        )
        if best is None or candidate[:3] > best[:3]:
            best = candidate
    if best is None:
        return None
    return best[3], float(best[0])


def _target_sense_rows(
    conn: sqlite3.Connection, sense_ids: Sequence[int]
) -> list[sqlite3.Row]:
    if not sense_ids:
        return []
    placeholders = ",".join("?" for _ in sense_ids)
    return conn.execute(
        "SELECT s.id, s.term_id, t.norm, t.display, t.lexicon_id, s.definition, "
        "s.source, s.confidence, s.usage_count, s.definition_vector "
        "FROM senses s JOIN terms t ON t.id = s.term_id "
        f"WHERE s.id IN ({placeholders})",
        list(sense_ids),
    ).fetchall()


def _apply_replacements(text: str, replacements: Sequence[tuple[int, int, str]]) -> str:
    # Greedy non-overlapping selection: leftmost first, longest span wins on ties.
    ordered = sorted(
        (
            (int(start), int(end), replacement)
            for start, end, replacement in replacements
            if 0 <= int(start) <= int(end) <= len(text)
        ),
        key=lambda item: (item[0], -(item[1] - item[0])),
    )
    chosen: list[tuple[int, int, str]] = []
    last_end = -1
    for start, end, replacement in ordered:
        if start < last_end:
            continue
        chosen.append((start, end, replacement))
        last_end = end
    result = text
    for start, end, replacement in reversed(chosen):
        result = result[:start] + replacement + result[end:]
    return result


def _match_case(target: str, source: str) -> str:
    if not target or not source:
        return target
    source_first = source[0]
    target_first = target[0]
    if source_first.isupper() and target_first.islower():
        return target_first.upper() + target[1:]
    if source_first.islower() and target_first.isupper():
        rest = target[1:]
        # Lower a title-cased dictionary form, but leave acronyms and code names
        # such as GPT, GitHub, or timestamp_token alone.
        if rest and rest.islower() and rest.isalpha():
            return target_first.lower() + rest
    return target
