"""Read-side queries: browse, hybrid retrieval, word ledgers, overview, and grid."""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from typing import Any, Iterable, Sequence

import numpy as np

from .errors import ConfigError, NotFoundError, StorageError, ValidationError
from .grid import build_grid
from .lexicon import LexiconService, LexiconView, _cosine, _unpack
from .taxonomy import sense_class_ids, taxonomy_overlay
from .timeutil import now_ms
from .tokenize import content_tokens, has_control, normalize_term, tokenize
from .trends import stamp_token, term_activities, term_activity, trending

RRF_K = 60
CANDIDATE_LIMIT = 500


def _chunks(values: Sequence[Any], size: int = 300) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _placeholders(count: int) -> str:
    return ",".join("?" for _ in range(count))


class VectorIndex:
    """A process-local vector snapshot keyed by the store mutation epoch."""

    def __init__(self, service: LexiconService) -> None:
        self.service = service
        self.db = service.db
        self._lock = threading.RLock()
        self._epoch = -1
        self._sense_ids = np.zeros(0, dtype=np.int64)
        self._term_ids = np.zeros(0, dtype=np.int64)
        self._lexicons: list[str] = []
        self._vectors = np.zeros((0, 0), dtype=np.float32)
        self._sources: list[str] = []
        self._positions: dict[int, int] = {}
        self._log_seq = 0
        self._full_rebuilds = 0

    def _full_refresh(self, epoch: int, log_seq: int) -> None:
        self._full_rebuilds += 1
        rows = self.db.connection().execute(
            "SELECT s.id, s.term_id, t.lexicon_id, s.definition_vector, s.source "
            "FROM senses s JOIN terms t ON t.id = s.term_id ORDER BY s.id"
        ).fetchall()
        if not rows:
            self._sense_ids = np.zeros(0, dtype=np.int64)
            self._term_ids = np.zeros(0, dtype=np.int64)
            self._lexicons = []
            self._vectors = np.zeros((0, 0), dtype=np.float32)
            self._sources = []
            self._positions = {}
            self._log_seq = log_seq
            self._epoch = epoch
            return
        dims = {len(row["definition_vector"] or b"") // 4 for row in rows}
        if len(dims) != 1:
            raise StorageError("Stored sense vectors have inconsistent dimensions")
        self._sense_ids = np.asarray([int(row["id"]) for row in rows], dtype=np.int64)
        self._term_ids = np.asarray([int(row["term_id"]) for row in rows], dtype=np.int64)
        self._lexicons = [str(row["lexicon_id"]) for row in rows]
        self._sources = [str(row["source"]) for row in rows]
        self._vectors = np.vstack(
            [np.frombuffer(row["definition_vector"], dtype=np.float32) for row in rows]
        )
        self._positions = {
            int(sense_id): index for index, sense_id in enumerate(self._sense_ids)
        }
        self._log_seq = log_seq
        self._epoch = epoch

    def _apply_vector_log(self, sense_ids: Sequence[int], epoch: int, log_seq: int) -> bool:
        if not sense_ids:
            self._log_seq = log_seq
            self._epoch = epoch
            return True
        dim = self._vectors.shape[1]
        rows: list[dict[str, Any]] = []
        for start in range(0, len(sense_ids), 300):
            chunk = list(sense_ids[start:start + 300])
            marks = ",".join("?" for _ in chunk)
            found = self.db.connection().execute(
                "SELECT s.id, s.term_id, t.lexicon_id, s.definition_vector, s.source "
                "FROM senses s JOIN terms t ON t.id = s.term_id "
                f"WHERE s.id IN ({marks})",
                chunk,
            ).fetchall()
            rows.extend(dict(row) for row in found)
        found_ids = {int(row["id"]) for row in rows}
        deleted_ids = [sid for sid in sense_ids if sid not in found_ids and sid in self._positions]
        if deleted_ids:
            drop_positions = {self._positions[sid] for sid in deleted_ids}
            keep_mask = np.ones(len(self._sense_ids), dtype=bool)
            for pos in drop_positions:
                keep_mask[pos] = False
            self._sense_ids = self._sense_ids[keep_mask]
            self._term_ids = self._term_ids[keep_mask]
            self._lexicons = [v for i, v in enumerate(self._lexicons) if keep_mask[i]]
            self._sources = [v for i, v in enumerate(self._sources) if keep_mask[i]]
            self._vectors = (
                self._vectors[keep_mask]
                if self._sense_ids.size
                else np.zeros((0, dim), dtype=np.float32)
            )
            self._positions = {
                int(sid): idx for idx, sid in enumerate(self._sense_ids)
            }
        for row in rows:
            vector = np.frombuffer(row["definition_vector"], dtype=np.float32)
            if vector.size != dim:
                return False
            row["vector"] = vector
        new_sense_ids: list[int] = []
        new_term_ids: list[int] = []
        new_lexicons: list[str] = []
        new_sources: list[str] = []
        new_vectors: list[np.ndarray] = []
        for row in rows:
            sense_id = int(row["id"])
            position = self._positions.get(sense_id)
            if position is not None:
                self._sense_ids[position] = sense_id
                self._term_ids[position] = int(row["term_id"])
                self._lexicons[position] = str(row["lexicon_id"])
                self._sources[position] = str(row["source"])
                self._vectors[position] = row["vector"]
            else:
                new_sense_ids.append(sense_id)
                new_term_ids.append(int(row["term_id"]))
                new_lexicons.append(str(row["lexicon_id"]))
                new_sources.append(str(row["source"]))
                new_vectors.append(row["vector"])
        if new_sense_ids:
            start = len(self._sense_ids)
            self._sense_ids = np.concatenate(
                [self._sense_ids, np.asarray(new_sense_ids, dtype=np.int64)]
            )
            self._term_ids = np.concatenate(
                [self._term_ids, np.asarray(new_term_ids, dtype=np.int64)]
            )
            self._lexicons.extend(new_lexicons)
            self._sources.extend(new_sources)
            self._vectors = (
                np.vstack([self._vectors, np.stack(new_vectors)])
                if self._vectors.shape[0]
                else np.stack(new_vectors)
            )
            for offset, sense_id in enumerate(new_sense_ids):
                self._positions[sense_id] = start + offset
        self._log_seq = log_seq
        self._epoch = epoch
        return True

    def refresh(self) -> None:
        with self._lock:
            epoch = self.db.mutation_epoch()
            if epoch == self._epoch:
                return
            conn = self.db.connection()
            max_seq = int(
                conn.execute("SELECT COALESCE(MAX(seq), 0) FROM sense_vector_log").fetchone()[0]
            )
            if self._sense_ids.size and max_seq >= self._log_seq:
                if max_seq == self._log_seq:
                    count = int(conn.execute("SELECT COUNT(*) FROM senses").fetchone()[0])
                    if count == len(self._sense_ids):
                        self._epoch = epoch
                        return
                else:
                    changes = conn.execute(
                        "SELECT sense_id FROM sense_vector_log WHERE seq > ? ORDER BY seq",
                        (self._log_seq,),
                    ).fetchall()
                    changed_ids = list(
                        dict.fromkeys(int(row["sense_id"]) for row in changes)
                    )
                    if self._apply_vector_log(changed_ids, epoch, max_seq):
                        count = int(
                            conn.execute("SELECT COUNT(*) FROM senses").fetchone()[0]
                        )
                        if count == len(self._sense_ids):
                            return
            self._full_refresh(epoch, max_seq)

    def search(
        self,
        query_vector: Sequence[float] | np.ndarray,
        lexicon_ids: Sequence[str],
        weights: dict[str, float],
        *,
        limit: int = 200,
        min_score: float | None = None,
    ) -> list[dict[str, Any]]:
        self.refresh()
        with self._lock:
            if len(self._lexicons) == 0:
                return []
            query = np.asarray(query_vector, dtype=np.float32)
            if query.ndim != 1 or query.size != self._vectors.shape[1]:
                raise ConfigError("The query vector does not match the stored embedding space")
            allowed = set(lexicon_ids)
            positions = [index for index, value in enumerate(self._lexicons) if value in allowed]
            if not positions:
                return []
            index = np.asarray(positions, dtype=np.int64)
            scores = self._vectors[index] @ query
            factors = np.asarray(
                [0.75 + 0.25 * float(weights.get(self._lexicons[pos], 1.0)) for pos in positions],
                dtype=np.float32,
            )
            scores = scores * factors
            take = min(len(scores), max(1, int(limit)))
            order = [int(position) for position in np.argsort(-scores)[:take]]
            if min_score is not None:
                order = [position for position in order if scores[position] >= min_score]
            return [
                {
                    "sense_id": int(self._sense_ids[positions[int(position)]]),
                    "term_id": int(self._term_ids[positions[int(position)]]),
                    "lexicon_id": self._lexicons[positions[int(position)]],
                    "source": self._sources[positions[int(position)]],
                    "vector_score": round(float(scores[int(position)]), 6),
                }
                for position in order
            ]


class RetrievalService:
    def __init__(self, service: LexiconService) -> None:
        self.service = service
        self.db = service.db
        self.config = service.config
        self.models = service.models
        self.index = VectorIndex(service)

    # -- mixed browsing ---------------------------------------------------------

    def browse(
        self,
        owner: Any,
        *,
        scope: str = "human",
        model: str | None = None,
        query: str | None = None,
        sort: str = "usage",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        view = self.service.resolve_view(owner, scope, model)
        if query and str(query).strip():
            return self.search(
                owner,
                scope=scope,
                model=model,
                query=str(query),
                limit=limit,
                offset=offset,
            )
        limit, offset = _page(limit, offset)
        if not view.ids:
            return _page_result([], 0, limit, offset, view)
        conn = self.db.connection()
        sort_key = str(sort or "usage").lower()
        if sort_key not in {"usage", "recent", "alpha"}:
            raise ValidationError("sort must be usage, recent, or alpha")
        total = self._count_norms(conn, view)
        order = {
            "usage": "usage DESC, last_seen DESC, norm ASC",
            "recent": "last_seen DESC, usage DESC, norm ASC",
            "alpha": "norm ASC",
        }[sort_key]
        rows = self._browse_rows(conn, view, order, limit, offset)
        norms = [str(row["norm"]) for row in rows]
        items = self._summaries(conn, view, norms)
        return _page_result(items, total, limit, offset, view)

    def search(
        self,
        owner: Any,
        *,
        scope: str = "human",
        model: str | None = None,
        query: str,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        view = self.service.resolve_view(owner, scope, model)
        limit, offset = _page(limit, offset)
        text = str(query or "").strip()
        if not text:
            return self.browse(owner, scope=scope, model=model, limit=limit, offset=offset)
        if len(text) > 500:
            raise ValidationError("query is longer than 500 characters")
        if has_control(text, allow_whitespace=True):
            raise ValidationError("query contains a control character")
        if not view.ids:
            return _page_result([], 0, limit, offset, view)
        conn = self.db.connection()
        exact = None
        try:
            exact = normalize_term(text)
        except ValueError:
            exact = None
        query_vector = self.models.embed([text], kind="query", write_cache=False)[0]
        candidate_limit = min(CANDIDATE_LIMIT, max(64, (offset + limit) * 8))
        vector_hits = self.index.search(
            query_vector,
            view.ids,
            view.weights,
            limit=candidate_limit,
            min_score=self.config.retrieval_min,
        )
        lexical_hits = self._fts_hits(conn, text, view.ids, limit=candidate_limit)
        fused: dict[int, float] = {}
        for rank, hit in enumerate(vector_hits, start=1):
            fused[int(hit["sense_id"])] = fused.get(int(hit["sense_id"]), 0.0) + 1.0 / (
                RRF_K + rank
            )
        for rank, hit in enumerate(lexical_hits, start=1):
            fused[int(hit["sense_id"])] = fused.get(int(hit["sense_id"]), 0.0) + 1.0 / (
                RRF_K + rank
            )
        exact_ids: list[int] = []
        if exact is not None:
            exact_ids = self._exact_sense_ids(conn, view, exact)
            for rank, sense_id in enumerate(exact_ids, start=1):
                fused[sense_id] = fused.get(sense_id, 0.0) + 1.0 / rank
        if not fused:
            return _page_result([], 0, limit, offset, view)
        sense_rows = self._sense_rows(conn, list(fused))
        best_by_norm: dict[str, tuple[float, int]] = {}
        term_by_sense = {int(row["id"]): int(row["term_id"]) for row in sense_rows}
        for row in sense_rows:
            sense_id = int(row["id"])
            norm = str(row["norm"])
            score = fused.get(sense_id, 0.0)
            if score > best_by_norm.get(norm, (-1.0, sense_id))[0]:
                best_by_norm[norm] = (score, sense_id)
        if exact is not None and exact in best_by_norm:
            score, sense_id = best_by_norm[exact]
            best_by_norm[exact] = (max(score, 0.95), sense_id)
        ordered = sorted(best_by_norm, key=lambda norm: (-best_by_norm[norm][0], norm))
        sliced = ordered[offset:offset + limit]
        preferred_by_term = {
            term_by_sense[sense_id]: sense_id
            for norm in sliced
            for _, sense_id in [best_by_norm[norm]]
            if sense_id in term_by_sense
        }
        items = self._summaries(conn, view, sliced, preferred_by_term)
        for item in items:
            item["score"] = round(best_by_norm.get(item["norm"], (0.0, 0))[0], 6)
        total = len(ordered)
        payload = _page_result(items, total, limit, offset, view)
        payload["query"] = text
        return payload

    def _browse_rows(
        self,
        conn: sqlite3.Connection,
        view: LexiconView,
        order: str,
        limit: int,
        offset: int,
    ) -> list[Any]:
        if not view.ids:
            return []
        if len(view.ids) <= 300:
            placeholders = _placeholders(len(view.ids))
            return conn.execute(
                "SELECT t.norm AS norm, SUM(COALESCE(ts.count, 0)) AS usage, "
                "MAX(ts.last_seen) AS last_seen "
                "FROM terms t LEFT JOIN term_stats ts ON ts.term_id = t.id "
                f"WHERE t.lexicon_id IN ({placeholders}) GROUP BY t.norm "
                f"ORDER BY {order} LIMIT ? OFFSET ?",
                (*view.ids, limit, offset),
            ).fetchall()
        merged: dict[str, dict[str, Any]] = {}
        for chunk in _chunks(view.ids, 300):
            placeholders = _placeholders(len(chunk))
            rows = conn.execute(
                "SELECT t.norm AS norm, SUM(COALESCE(ts.count, 0)) AS usage, "
                "MAX(ts.last_seen) AS last_seen "
                "FROM terms t LEFT JOIN term_stats ts ON ts.term_id = t.id "
                f"WHERE t.lexicon_id IN ({placeholders}) GROUP BY t.norm",
                chunk,
            ).fetchall()
            for row in rows:
                norm = str(row["norm"])
                current = merged.setdefault(
                    norm, {"norm": norm, "usage": 0, "last_seen": None}
                )
                current["usage"] += int(row["usage"] or 0)
                if row["last_seen"] and (
                    current["last_seen"] is None or row["last_seen"] > current["last_seen"]
                ):
                    current["last_seen"] = row["last_seen"]
        if order.startswith("usage"):
            return sorted(
                merged.values(),
                key=lambda item: (-int(item["usage"]), -(item["last_seen"] or 0), item["norm"]),
            )[offset:offset + limit]
        if order.startswith("recent"):
            return sorted(
                merged.values(),
                key=lambda item: (-(item["last_seen"] or 0), -int(item["usage"]), item["norm"]),
            )[offset:offset + limit]
        return sorted(merged.values(), key=lambda item: item["norm"])[offset:offset + limit]

    def _count_norms(self, conn: sqlite3.Connection, view: LexiconView) -> int:
        if not view.ids:
            return 0
        if len(view.ids) <= 300:
            placeholders = _placeholders(len(view.ids))
            row = conn.execute(
                "SELECT COUNT(DISTINCT t.norm) AS n FROM terms t "
                f"WHERE t.lexicon_id IN ({placeholders})",
                view.ids,
            ).fetchone()
            return int(row["n"]) if row is not None else 0
        norms: set[str] = set()
        for chunk in _chunks(view.ids, 300):
            placeholders = _placeholders(len(chunk))
            rows = conn.execute(
                "SELECT DISTINCT t.norm FROM terms t "
                f"WHERE t.lexicon_id IN ({placeholders})",
                chunk,
            ).fetchall()
            norms.update(str(row["norm"]) for row in rows)
        return len(norms)

    def _fts_hits(
        self,
        conn: sqlite3.Connection,
        query: str,
        lexicon_ids: Sequence[str],
        *,
        limit: int,
    ) -> list[dict[str, Any]]:
        tokens = [token.norm for token in content_tokens(query)]
        if not tokens:
            tokens = [
                token.norm
                for token in tokenize(query)
                if len(token.norm) >= 2 and not token.norm.isdigit()
            ]
        tokens = [
            t.replace("\x00", "").strip()
            for t in dict.fromkeys(tokens)
            if t and t.replace("\x00", "").strip()
        ][:16]
        if not tokens:
            return []
        match = " OR ".join('"' + token.replace('"', '""') + '"' for token in tokens)
        hits: list[dict[str, Any]] = []
        for chunk in _chunks(list(lexicon_ids), 300):
            placeholders = _placeholders(len(chunk))
            try:
                rows = conn.execute(
                    "SELECT rowid AS sense_id, term_id, lexicon_id, bm25(sense_fts) AS rank "
                    "FROM sense_fts WHERE sense_fts MATCH ? "
                    f"AND lexicon_id IN ({placeholders}) ORDER BY rank LIMIT ?",
                    (match, *chunk, limit),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
            for row in rows:
                hits.append(
                    {
                        "sense_id": int(row["sense_id"]),
                        "term_id": int(row["term_id"]),
                        "lexicon_id": str(row["lexicon_id"]),
                        "rank": float(row["rank"]),
                    }
                )
        hits.sort(key=lambda hit: hit["rank"])
        return hits[:limit]

    def _exact_sense_ids(
        self, conn: sqlite3.Connection, view: LexiconView, norm: str
    ) -> list[int]:
        ids: list[int] = []
        for chunk in _chunks(view.ids, 300):
            placeholders = _placeholders(len(chunk))
            rows = conn.execute(
                "SELECT s.id FROM senses s JOIN terms t ON t.id = s.term_id "
                f"WHERE t.norm = ? AND t.lexicon_id IN ({placeholders}) ORDER BY s.id",
                (norm, *chunk),
            ).fetchall()
            ids.extend(int(row["id"]) for row in rows)
        return ids

    def _sense_rows(
        self, conn: sqlite3.Connection, sense_ids: Sequence[int]
    ) -> list[sqlite3.Row]:
        rows: list[sqlite3.Row] = []
        for chunk in _chunks(list(dict.fromkeys(sense_ids)), 300):
            placeholders = _placeholders(len(chunk))
            found = conn.execute(
                "SELECT s.id, s.term_id, s.definition, s.source, s.confidence, "
                "t.norm, t.display, t.lexicon_id "
                "FROM senses s JOIN terms t ON t.id = s.term_id "
                f"WHERE s.id IN ({placeholders})",
                chunk,
            ).fetchall()
            rows.extend(found)
        return rows

    # -- summaries --------------------------------------------------------------

    def _summaries(
        self,
        conn: sqlite3.Connection,
        view: LexiconView,
        norms: Sequence[str],
        preferred_senses: dict[int, int] | None = None,
    ) -> list[dict[str, Any]]:
        values = [norm for norm in norms if norm]
        if not values:
            return []
        rows = self._terms_for_norms(conn, view, values)
        if not rows:
            return []
        term_ids = [int(row["id"]) for row in rows]
        senses = self._senses_for_terms(conn, term_ids)
        sense_by_term: dict[int, list[sqlite3.Row]] = {}
        for row in senses:
            sense_by_term.setdefault(int(row["term_id"]), []).append(row)
        lanes_by_norm: dict[str, list[dict[str, Any]]] = {}
        now = now_ms()
        activity_cache = term_activities(
            conn, term_ids, now_ms=now, window_days=14, spark_days=14
        )
        preferred = preferred_senses or {}
        for row in rows:
            term_id = int(row["id"])
            lanes_by_norm.setdefault(str(row["norm"]), []).append(
                self._lane_summary(
                    conn,
                    row,
                    sense_by_term.get(term_id, []),
                    view.weights.get(str(row["lexicon_id"]), 1.0),
                    now,
                    activity_cache,
                    preferred_sense_id=preferred.get(term_id),
                )
            )
        result: list[dict[str, Any]] = []
        for norm in values:
            lanes = lanes_by_norm.get(norm)
            if not lanes:
                continue
            result.append(
                _merge_lanes(
                    norm, lanes, governance=self.service.config.governance
                )
            )
        return result

    def _terms_for_norms(
        self, conn: sqlite3.Connection, view: LexiconView, norms: Sequence[str]
    ) -> list[sqlite3.Row]:
        rows: list[sqlite3.Row] = []
        for lexicon_chunk in _chunks(view.ids, 200):
            for norm_chunk in _chunks(norms, 200):
                lexicon_placeholders = _placeholders(len(lexicon_chunk))
                norm_placeholders = _placeholders(len(norm_chunk))
                found = conn.execute(
                    "SELECT t.id, t.norm, t.display, t.lexicon_id, t.stem, "
                    "l.kind AS lexicon_kind, l.model, l.label AS lexicon_label, "
                    "ts.count AS usage, ts.first_seen, ts.last_seen "
                    "FROM terms t JOIN lexicons l ON l.id = t.lexicon_id "
                    "LEFT JOIN term_stats ts ON ts.term_id = t.id "
                    f"WHERE t.lexicon_id IN ({lexicon_placeholders}) "
                    f"AND t.norm IN ({norm_placeholders})",
                    (*lexicon_chunk, *norm_chunk),
                ).fetchall()
                rows.extend(found)
        return rows

    def _terms_by_ids(
        self, conn: sqlite3.Connection, term_ids: Sequence[int]
    ) -> list[sqlite3.Row]:
        rows: list[sqlite3.Row] = []
        for chunk in _chunks(list(dict.fromkeys(term_ids)), 300):
            placeholders = _placeholders(len(chunk))
            found = conn.execute(
                "SELECT t.id, t.norm, t.display, t.lexicon_id, t.stem, "
                "l.kind AS lexicon_kind, l.model, l.label AS lexicon_label, "
                "ts.count AS usage, ts.first_seen, ts.last_seen "
                "FROM terms t JOIN lexicons l ON l.id = t.lexicon_id "
                "LEFT JOIN term_stats ts ON ts.term_id = t.id "
                f"WHERE t.id IN ({placeholders})",
                chunk,
            ).fetchall()
            rows.extend(found)
        return rows

    def _senses_for_terms(
        self, conn: sqlite3.Connection, term_ids: Sequence[int]
    ) -> list[sqlite3.Row]:
        rows: list[sqlite3.Row] = []
        for chunk in _chunks(list(dict.fromkeys(term_ids)), 300):
            placeholders = _placeholders(len(chunk))
            found = conn.execute(
                "SELECT s.id, s.term_id, s.definition, s.definition_vector, s.source, "
                "s.model, s.confidence, s.usage_count, s.first_seen, s.last_seen, "
                "s.created_at, s.updated_at, s.current_revision_id, s.context_vector, "
                "s.context_count, s.dim, s.approved_revision_id, s.approved_at, "
                "s.approved_by, ar.definition AS approved_definition "
                "FROM senses s LEFT JOIN sense_revisions ar "
                "ON ar.id = s.approved_revision_id "
                "WHERE s.term_id IN (" + placeholders + ") ORDER BY s.id",
                chunk,
            ).fetchall()
            rows.extend(found)
        return rows

    def _dominant_sense(self, senses: Sequence[sqlite3.Row]) -> sqlite3.Row | None:
        if not senses:
            return None
        return max(
            senses,
            key=lambda row: (
                int(row["usage_count"] or 0),
                float(row["confidence"] or 0.0),
                int(row["id"]),
            ),
        )

    def _lane_summary(
        self,
        conn: sqlite3.Connection,
        term_row: sqlite3.Row,
        senses: Sequence[sqlite3.Row],
        weight: float,
        now: int,
        activity_cache: dict[int, dict[str, Any]],
        preferred_sense_id: int | None = None,
    ) -> dict[str, Any]:
        term_id = int(term_row["id"])
        selected = (
            next(
                (sense for sense in senses if int(sense["id"]) == int(preferred_sense_id)),
                None,
            )
            if preferred_sense_id is not None
            else None
        )
        dominant = selected or self._dominant_sense(senses)
        activity = activity_cache.get(term_id)
        if activity is None:
            activity = term_activity(conn, term_id, now_ms=now, window_days=14, spark_days=14)
            activity_cache[term_id] = activity
        approved_senses = sorted(
            (sense for sense in senses if sense["approved_revision_id"] is not None),
            key=lambda sense: (
                -int(sense["usage_count"] or 0),
                -float(sense["confidence"] or 0.0),
                -int(sense["id"]),
            ),
        )
        approved_payload = [
            {
                "sense_id": int(sense["id"]),
                "revision_id": int(sense["approved_revision_id"]),
                "definition": str(sense["approved_definition"] or ""),
                "current_revision_id": (
                    int(sense["current_revision_id"])
                    if sense["current_revision_id"] is not None
                    else None
                ),
                "stale": sense["current_revision_id"] is None
                or int(sense["current_revision_id"]) != int(sense["approved_revision_id"]),
                "approved_at": int(sense["approved_at"]) if sense["approved_at"] else None,
                "approved_by": sense["approved_by"],
                "usage_count": int(sense["usage_count"] or 0),
            }
            for sense in approved_senses
        ]
        effective_definition, effective_revision_id, effective_status = (
            self._effective(
                definition=str(dominant["definition"]),
                approved_definition=str(dominant["approved_definition"] or ""),
                approved_revision_id=(
                    int(dominant["approved_revision_id"])
                    if dominant["approved_revision_id"] is not None
                    else None
                ),
                current_revision_id=(
                    int(dominant["current_revision_id"])
                    if dominant["current_revision_id"] is not None
                    else None
                ),
                provisional=bool(
                    dominant is None or str(dominant["source"]) == "surface"
                ),
            )
            if dominant is not None
            else ("", None, "provisional")
        )
        return {
            "term_id": term_id,
            "lexicon_id": str(term_row["lexicon_id"]),
            "lexicon_kind": str(term_row["lexicon_kind"]),
            "lexicon_label": str(term_row["lexicon_label"]),
            "model": str(term_row["model"]) if term_row["model"] is not None else None,
            "weight": round(weight, 4),
            "term": str(term_row["display"]),
            "matched": selected is not None,
            "sense_id": int(dominant["id"]) if dominant is not None else None,
            "definition": str(dominant["definition"]) if dominant is not None else "",
            "effective_definition": effective_definition,
            "effective_revision_id": effective_revision_id,
            "effective_status": effective_status,
            "source": str(dominant["source"]) if dominant is not None else "",
            "confidence": float(dominant["confidence"]) if dominant is not None else 0.0,
            "measured_confidence": (
                self._measured_confidence(dominant) if dominant is not None else 0.0
            ),
            "provisional": bool(dominant is None or str(dominant["source"]) == "surface"),
            "approved": bool(approved_payload),
            "approved_definition": approved_payload[0]["definition"] if approved_payload else "",
            "approved_senses": approved_payload,
            "sense_count": len(senses),
            "usage": int(term_row["usage"] or 0),
            "first_seen": int(term_row["first_seen"]) if term_row["first_seen"] else None,
            "last_seen": int(term_row["last_seen"]) if term_row["last_seen"] else None,
            "activity": activity,
        }

    # -- detail -----------------------------------------------------------------

    def detail(
        self,
        owner: Any,
        *,
        scope: str = "human",
        model: str | None = None,
        term: str,
    ) -> dict[str, Any]:
        view = self.service.resolve_view(owner, scope, model)
        try:
            norm = normalize_term(term)
        except ValueError as exc:
            raise ValidationError(f"invalid term: {exc}") from exc
        if not view.ids:
            raise NotFoundError("No lexicon exists for that view")
        conn = self.db.connection()
        term_rows = self._terms_for_norms(conn, view, [norm])
        if not term_rows:
            raise NotFoundError("That term is not in this view")
        term_ids = [int(row["id"]) for row in term_rows]
        sense_rows = self._senses_for_terms(conn, term_ids)
        sense_ids = [int(row["id"]) for row in sense_rows]
        revisions = self._revisions(conn, sense_ids)
        surfaces = self._surfaces(conn, term_ids)
        occurrences = self._occurrences(conn, term_ids, limit=60)
        relations = self._relations(conn, sense_ids)
        clarifications = self._clarifications(conn, sense_ids)
        related = self._related_terms(conn, view, term_rows)
        now = now_ms()
        lanes: list[dict[str, Any]] = []
        primary_lane: dict[str, Any] | None = None
        for row in term_rows:
            lane_senses = [sense for sense in sense_rows if int(sense["term_id"]) == int(row["id"])]
            weight = view.weights.get(str(row["lexicon_id"]), 1.0)
            activity = term_activity(conn, int(row["id"]), now_ms=now, window_days=14, spark_days=30)
            stamp = stamp_token(conn, int(row["id"]), limit=96)
            lane: dict[str, Any] = {
                "term_id": int(row["id"]),
                "lexicon_id": str(row["lexicon_id"]),
                "lexicon_kind": str(row["lexicon_kind"]),
                "lexicon_label": str(row["lexicon_label"]),
                "model": str(row["model"]) if row["model"] is not None else None,
                "term": str(row["display"]),
                "stem": str(row["stem"]) if row["stem"] else None,
                "weight": round(weight, 4),
                "activity": activity,
                "timestamp_token": stamp,
                "senses": [
                    self._sense_payload(sense, revisions.get(int(sense["id"]), []))
                    for sense in lane_senses
                ],
            }
            lanes.append(lane)
            if primary_lane is None or (
                lane["weight"], lane["activity"]["total"], len(lane["senses"])
            ) > (
                primary_lane["weight"],
                primary_lane["activity"]["total"],
                len(primary_lane["senses"]),
            ):
                primary_lane = lane
        primary = (
            primary_lane
            if primary_lane is not None and primary_lane["senses"]
            else max(lanes, key=lambda lane: (len(lane["senses"]), lane["weight"]))
        )
        flat_senses = []
        for lane in lanes:
            for sense in lane["senses"]:
                sense_copy = dict(sense)
                sense_copy["lexicon_id"] = lane["lexicon_id"]
                sense_copy["term_id"] = lane["term_id"]
                sense_copy["term"] = lane["term"]
                flat_senses.append(sense_copy)
        flat_senses.sort(
            key=lambda sense: (
                -sense["usage_count"],
                -sense["confidence"],
                sense["id"],
            )
        )
        term_to_node = {int(row["id"]): str(row["norm"]) for row in term_rows}
        overlay = taxonomy_overlay(conn, view.owner_id, term_to_node)
        classes_by_sense = sense_class_ids(conn, sense_ids)
        for lane in lanes:
            for sense in lane["senses"]:
                sense["class_ids"] = classes_by_sense.get(int(sense["id"]), [])
        for sense in flat_senses:
            sense["class_ids"] = classes_by_sense.get(int(sense["id"]), [])
        total_activity = _merge_activities([lane["activity"] for lane in lanes])
        usage_counts = [int(sense["usage_count"] or 0) for sense in flat_senses]
        ambiguity = _normalized_entropy(usage_counts) if len(usage_counts) > 1 else 0.0
        timeline = [
            {"bucket": str(point["day"]), "count": int(point["count"])}
            for point in total_activity["spark"]
        ]
        return {
            "owner_id": view.owner_id,
            "ambiguity": round(ambiguity, 4),
            "scope": view.scope,
            "model": view.model,
            "governance": self.service.config.governance,
            "norm": norm,
            "term": primary["term"],
            "stem": primary.get("stem"),
            "stamp_total": primary["timestamp_token"]["total"],
            "timestamp_token": primary["timestamp_token"],
            "primary_term_id": primary["term_id"],
            "primary_lexicon_id": primary["lexicon_id"],
            "activity": total_activity,
            "pragmatics": self._pragmatics(conn, term_ids),
            "lanes": lanes,
            "senses": flat_senses,
            "occurrences": occurrences,
            "variants": surfaces,
            "relations": relations,
            "clarifications": clarifications,
            "related": related,
            "taxonomy": overlay["classes"],
            "lexicons": [self._lexicon_ref(row) for row in view.lexicons],
            "timeline": timeline,
            "spark": total_activity["spark"],
        }

    def _lexicon_ref(self, row: Any) -> dict[str, Any]:
        return {
            "id": row.id,
            "owner_id": row.owner_id,
            "kind": row.kind,
            "model": row.model,
            "label": row.label,
            "weight": row.weight,
        }

    def _revisions(
        self, conn: sqlite3.Connection, sense_ids: Sequence[int]
    ) -> dict[int, list[sqlite3.Row]]:
        result: dict[int, list[sqlite3.Row]] = {}
        for chunk in _chunks(list(sense_ids), 300):
            placeholders = _placeholders(len(chunk))
            rows = conn.execute(
                "SELECT r.id, r.sense_id, r.definition, r.source, r.model, r.confidence, "
                "r.observation_id, r.observed_at, r.created_at, r.note "
                "FROM sense_revisions r WHERE r.sense_id IN (" + placeholders + ") "
                "ORDER BY r.observed_at DESC, r.id DESC",
                chunk,
            ).fetchall()
            for row in rows:
                result.setdefault(int(row["sense_id"]), []).append(row)
        return result

    def _measured_confidence(self, sense: sqlite3.Row) -> float:
        base = float(sense["confidence"])
        uses = int(sense["usage_count"] or 0)
        if uses <= 0:
            return round(base, 4)
        definition = sense["definition_vector"]
        context = sense["context_vector"]
        if definition is None or context is None or int(sense["context_count"] or 0) <= 0:
            fit = 0.0
        else:
            fit = max(
                0.0,
                min(
                    1.0,
                    _cosine(
                        _unpack(definition, int(sense["dim"])),
                        _unpack(context, int(sense["dim"])),
                    ),
                ),
            )
        prior = 2.0
        posterior = (base * prior + fit * uses) / (prior + uses)
        return round(max(0.0, min(1.0, posterior)), 4)

    def _effective(
        self,
        *,
        definition: str,
        approved_definition: str,
        approved_revision_id: int | None,
        current_revision_id: int | None,
        provisional: bool,
    ) -> tuple[str, int | None, str]:
        """Choose the meaning a reader should use under the governance mode."""
        if provisional:
            return "", current_revision_id, "provisional"
        if self.service.config.governance == "steward" and approved_revision_id is not None:
            return approved_definition, approved_revision_id, "approved"
        status = (
            "current" if self.service.config.governance == "current" else "proposal"
        )
        return definition, current_revision_id, status

    def _sense_payload(
        self, sense: sqlite3.Row, revisions: Sequence[sqlite3.Row]
    ) -> dict[str, Any]:
        provisional = str(sense["source"]) == "surface"
        approved_revision_id = (
            int(sense["approved_revision_id"])
            if sense["approved_revision_id"] is not None
            else None
        )
        current_revision_id = (
            int(sense["current_revision_id"])
            if sense["current_revision_id"] is not None
            else None
        )
        definition = "" if provisional else str(sense["definition"])
        approved_definition = (
            str(sense["approved_definition"] or "")
            if approved_revision_id is not None
            else ""
        )
        effective_definition, effective_revision_id, effective_status = self._effective(
            definition=definition,
            approved_definition=approved_definition,
            approved_revision_id=approved_revision_id,
            current_revision_id=current_revision_id,
            provisional=provisional,
        )
        return {
            "id": int(sense["id"]),
            "definition": definition,
            "effective_definition": effective_definition,
            "effective_revision_id": effective_revision_id,
            "effective_status": effective_status,
            "provisional": provisional,
            "source": str(sense["source"]),
            "model": str(sense["model"]) if sense["model"] is not None else None,
            "confidence": float(sense["confidence"]),
            "measured_confidence": self._measured_confidence(sense),
            "usage_count": int(sense["usage_count"]),
            "first_seen": int(sense["first_seen"]) if sense["first_seen"] else None,
            "last_seen": int(sense["last_seen"]) if sense["last_seen"] else None,
            "created_at": int(sense["created_at"]),
            "updated_at": int(sense["updated_at"]),
            "current_revision_id": sense["current_revision_id"],
            "approved": approved_revision_id is not None,
            "approved_revision_id": approved_revision_id,
            "approved_at": int(sense["approved_at"]) if sense["approved_at"] else None,
            "approved_by": sense["approved_by"],
            "approved_definition": approved_definition,
            "approval_stale": (
                approved_revision_id is not None
                and approved_revision_id != current_revision_id
            ),
            "revision_count": len(revisions),
            "revisions": [
                {
                    "id": int(row["id"]),
                    "definition": str(row["definition"]),
                    "source": str(row["source"]),
                    "model": str(row["model"]) if row["model"] is not None else None,
                    "confidence": float(row["confidence"]),
                    "observed_at": int(row["observed_at"]),
                    "created_at": int(row["created_at"]),
                    "note": row["note"],
                    "current": current_revision_id == int(row["id"]),
                    "approved": approved_revision_id == int(row["id"]),
                }
                for row in revisions
            ],
        }

    def _surfaces(
        self, conn: sqlite3.Connection, term_ids: Sequence[int]
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for chunk in _chunks(term_ids, 300):
            placeholders = _placeholders(len(chunk))
            rows = conn.execute(
                "SELECT surface, SUM(count) AS count, MIN(first_seen) AS first_seen "
                "FROM term_surfaces WHERE term_id IN (" + placeholders + ") "
                "GROUP BY surface ORDER BY count DESC, surface ASC",
                chunk,
            ).fetchall()
            result.extend(dict(row) for row in rows)
        return result

    def _pragmatics(
        self, conn: sqlite3.Connection, term_ids: Sequence[int]
    ) -> dict[str, list[dict[str, Any]]]:
        roles: dict[str, int] = {}
        sources: dict[str, int] = {}
        authors: dict[tuple[str, str, str | None], int] = {}
        for chunk in _chunks(term_ids, 300):
            placeholders = _placeholders(len(chunk))
            rows = conn.execute(
                "SELECT ob.role AS role, ob.source AS source, ob.author_kind AS author_kind, "
                "ob.author_name AS author_name, ob.model AS model, SUM(o.count) AS uses "
                "FROM occurrences o JOIN observations ob ON ob.id = o.observation_id "
                "WHERE o.term_id IN (" + placeholders + ") "
                "GROUP BY ob.role, ob.source, ob.author_kind, ob.author_name, ob.model",
                tuple(chunk),
            ).fetchall()
            for row in rows:
                uses = int(row["uses"] or 0)
                if uses <= 0:
                    continue
                role = str(row["role"] or "unknown")
                source = str(row["source"] or "unknown")
                authors_key = (
                    str(row["author_kind"] or "unknown"),
                    str(row["author_name"] or ""),
                    str(row["model"]) if row["model"] is not None else None,
                )
                roles[role] = roles.get(role, 0) + uses
                sources[source] = sources.get(source, 0) + uses
                authors[authors_key] = authors.get(authors_key, 0) + uses
        return {
            "roles": [
                {"role": role, "uses": uses}
                for role, uses in sorted(roles.items(), key=lambda item: (-item[1], item[0]))
            ],
            "sources": [
                {"source": source, "uses": uses}
                for source, uses in sorted(
                    sources.items(), key=lambda item: (-item[1], item[0])
                )
            ],
            "authors": [
                {
                    "author_kind": author_kind,
                    "author_name": author_name,
                    "model": model,
                    "uses": uses,
                }
                for (author_kind, author_name, model), uses in sorted(
                    authors.items(),
                    key=lambda item: (
                        -item[1],
                        item[0][0],
                        item[0][1],
                        item[0][2] or "",
                    ),
                )
            ],
        }

    def _occurrences(
        self, conn: sqlite3.Connection, term_ids: Sequence[int], *, limit: int
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for chunk in _chunks(term_ids, 300):
            placeholders = _placeholders(len(chunk))
            rows = conn.execute(
                "SELECT o.id, o.observation_id, o.term_id, o.sense_id, o.raw, o.count, "
                "o.observed_at, o.timestamp_token, o.context, o.similarity, o.assigned_by, "
                "ob.author_kind, ob.author_name, ob.model, ob.role, ob.source, "
                "ob.conversation_id, ob.text AS observation_text "
                "FROM occurrences o JOIN observations ob ON ob.id = o.observation_id "
                "WHERE o.term_id IN (" + placeholders + ") "
                "ORDER BY o.observed_at DESC, o.id DESC LIMIT ?",
                (*chunk, limit),
            ).fetchall()
            for row in rows:
                item = dict(row)
                text = str(item.pop("observation_text") or "")
                item["observation_text"] = text[:400]
                item["observation_length"] = len(text)
                result.append(item)
        result.sort(key=lambda item: (-int(item["observed_at"]), -int(item["id"])))
        return result[:limit]

    def _relations(
        self, conn: sqlite3.Connection, sense_ids: Sequence[int]
    ) -> list[dict[str, Any]]:
        if not sense_ids:
            return []
        placeholders = _placeholders(len(sense_ids))
        rows = conn.execute(
            "SELECT r.id, r.a_sense_id, r.b_sense_id, r.kind, r.note, r.created_at, "
            "sa.term_id AS a_term_id, sb.term_id AS b_term_id "
            "FROM sense_relations r "
            "JOIN senses sa ON sa.id = r.a_sense_id JOIN senses sb ON sb.id = r.b_sense_id "
            f"WHERE r.a_sense_id IN ({placeholders}) OR r.b_sense_id IN ({placeholders})",
            (*sense_ids, *sense_ids),
        ).fetchall()
        return [dict(row) for row in rows]

    def _clarifications(
        self, conn: sqlite3.Connection, sense_ids: Sequence[int]
    ) -> list[dict[str, Any]]:
        if not sense_ids:
            return []
        placeholders = _placeholders(len(sense_ids))
        rows = conn.execute(
            "SELECT id, owner_id, lexicon_id, a_sense_id, b_sense_id, question, status, "
            "resolution, note, created_at, resolved_at FROM clarifications "
            f"WHERE a_sense_id IN ({placeholders}) OR b_sense_id IN ({placeholders}) "
            "ORDER BY created_at DESC LIMIT 20",
            (*sense_ids, *sense_ids),
        ).fetchall()
        return [dict(row) for row in rows]

    def _related_terms(
        self,
        conn: sqlite3.Connection,
        view: LexiconView,
        term_rows: Sequence[sqlite3.Row],
    ) -> list[dict[str, Any]]:
        stems = {
            str(row["stem"])
            for row in term_rows
            if row["stem"]
        }
        if not stems:
            return []
        results: list[dict[str, Any]] = []
        for chunk in _chunks(view.ids, 200):
            placeholders = _placeholders(len(chunk))
            rows = conn.execute(
                "SELECT t.norm, t.display, t.stem, t.lexicon_id, COUNT(DISTINCT t.id) AS lanes "
                "FROM terms t WHERE t.lexicon_id IN (" + placeholders + ") "
                "AND t.stem IN (" + _placeholders(len(stems)) + ") "
                "GROUP BY t.norm, t.display, t.stem, t.lexicon_id",
                (*chunk, *sorted(stems)),
            ).fetchall()
            results.extend(dict(row) for row in rows)
        # The current word's own forms are not related vocabulary.
        own = {str(row["norm"]) for row in term_rows}
        return [item for item in results if item["norm"] not in own][:20]

    # -- dashboard and observations --------------------------------------------

    def observations(
        self,
        owner: Any,
        *,
        scope: str = "collated",
        model: str | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        view = self.service.resolve_view(owner, scope, model)
        if not view.ids:
            return []
        limit = max(1, min(int(limit), 100))
        rows: list[sqlite3.Row] = []
        conn = self.db.connection()
        for chunk in _chunks(view.ids, 300):
            placeholders = _placeholders(len(chunk))
            found = conn.execute(
                "SELECT id, owner_id, lexicon_id, author_kind, author_name, model, role, "
                "source, conversation_id, text, observed_at, timestamp_token, metadata "
                "FROM observations WHERE lexicon_id IN (" + placeholders + ") "
                "ORDER BY observed_at DESC, id DESC LIMIT ?",
                (*chunk, limit),
            ).fetchall()
            rows.extend(found)
        rows.sort(key=lambda row: (-int(row["observed_at"]), -int(row["id"])))
        result: list[dict[str, Any]] = []
        for row in rows[:limit]:
            item = dict(row)
            text = str(item.pop("text") or "")
            metadata = item.pop("metadata")
            parsed = {}
            try:
                parsed = json.loads(metadata or "{}")
                if not isinstance(parsed, dict):
                    parsed = {}
            except json.JSONDecodeError:
                parsed = {}
            provenance = parsed.get("atwintology") if isinstance(parsed, dict) else None
            item["text"] = text[:320]
            item["text_length"] = len(text)
            item["warnings"] = list(provenance.get("warnings") or []) if isinstance(provenance, dict) else []
            item["degraded"] = bool(provenance.get("degraded")) if isinstance(provenance, dict) else False
            result.append(item)
        return result

    def overview(
        self,
        owner: Any,
        *,
        scope: str = "human",
        model: str | None = None,
    ) -> dict[str, Any]:
        view = self.service.resolve_view(owner, scope, model)
        if not view.ids:
            return {
                "owner_id": view.owner_id,
                "scope": view.scope,
                "model": view.model,
                "lexicons": [],
                "counts": {
                    "terms": 0,
                    "senses": 0,
                    "observations": 0,
                    "uses": 0,
                    "open_clarifications": 0,
                },
                "trending": [],
                "top": [],
                "observations": [],
                "clarifications": [],
            }
        conn = self.db.connection()
        counts = self._view_counts(conn, view)
        trend_rows = trending(
            conn,
            view.ids,
            now_ms=now_ms(),
            window_days=14,
            limit=6,
        )
        trend_norms = [row["norm"] for row in trend_rows]
        summaries = {item["norm"]: item for item in self._summaries(conn, view, trend_norms)}
        trend_items = []
        for row in trend_rows:
            item = summaries.get(row["norm"])
            if item is not None:
                item = dict(item)
                item["recent"] = row["recent"]
                item["prior"] = row["prior"]
                item["velocity"] = row["velocity"]
                trend_items.append(item)
        top = self.browse(
            owner,
            scope=scope,
            model=model,
            sort="usage",
            limit=5,
            offset=0,
        )["items"]
        return {
            "owner_id": view.owner_id,
            "scope": view.scope,
            "model": view.model,
            "lexicons": [self._lexicon_ref(row) for row in view.lexicons],
            "counts": counts,
            "trending": trend_items,
            "top": top,
            "observations": self.observations(
                owner, scope=scope, model=model, limit=6
            ),
            "clarifications": self.service.list_clarifications(
                owner, status="open", limit=3
            ),
        }

    def _view_counts(self, conn: sqlite3.Connection, view: LexiconView) -> dict[str, int]:
        terms = self._count_norms(conn, view)
        senses = 0
        observations = 0
        uses = 0
        open_clarifications = 0
        for chunk in _chunks(view.ids, 300):
            placeholders = _placeholders(len(chunk))
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM senses s JOIN terms t ON t.id = s.term_id "
                f"WHERE t.lexicon_id IN ({placeholders})",
                chunk,
            ).fetchone()
            senses += int(row["n"]) if row is not None else 0
            row = conn.execute(
                "SELECT COALESCE(SUM(ts.count), 0) AS uses FROM terms t "
                "LEFT JOIN term_stats ts ON ts.term_id = t.id "
                f"WHERE t.lexicon_id IN ({placeholders})",
                chunk,
            ).fetchone()
            uses += int(row["uses"]) if row is not None else 0
            row = conn.execute(
                f"SELECT COUNT(*) AS n FROM observations WHERE lexicon_id IN ({placeholders})",
                chunk,
            ).fetchone()
            observations += int(row["n"]) if row is not None else 0
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM clarifications WHERE status = 'open' "
                f"AND lexicon_id IN ({placeholders})",
                chunk,
            ).fetchone()
            open_clarifications += int(row["n"]) if row is not None else 0
        return {
            "terms": terms,
            "senses": senses,
            "observations": observations,
            "uses": uses,
            "open_clarifications": open_clarifications,
        }

    # -- semantic grid ----------------------------------------------------------

    def resume(
        self,
        owner: Any,
        *,
        principal: Any = None,
        client_id: Any = None,
        since: int | None = None,
        limit: int = 200,
        scope: str = "collated",
        model: str | None = None,
        term_limit: int = 500,
        term_offset: int = 0,
        semantics_available: bool | None = None,
    ) -> dict[str, Any]:
        """Return the handoff checkpoint, the delta, and the current meanings.

        The language cursor is the durable boundary. If a handoff exists, its
        cursor is the default start, so the next agent sees exactly the events
        the leaving agent had not consumed. The terms are a snapshot of the
        effective meanings, included so a fresh process needs no prior memory.
        """
        self.service.resolve_view(owner, scope, model, principal=principal)
        handoff = self.service.latest_handoff(owner=owner, principal=principal)
        handoff_cursor = int(handoff["cursor_seq"]) if handoff is not None else None
        start = since if since is not None else handoff_cursor
        feed = self.service.language_updates(
            owner=owner,
            principal=principal,
            since=start,
            client_id=client_id,
            limit=limit,
        )
        grid = self.grid(owner, scope=scope, model=model)
        nodes = sorted(
            grid.get("nodes") or [],
            key=lambda node: (-int(node.get("usage") or 0), str(node.get("term") or "")),
        )
        total_terms = len(nodes)
        term_limit = max(1, min(int(term_limit), 2_000))
        term_offset = max(0, int(term_offset))
        selected = nodes[term_offset : term_offset + term_limit]
        terms = [
            {
                "term": node.get("term"),
                "norm": node.get("norm"),
                "sense_id": node.get("sense_id"),
                "effective_definition": node.get("effective_definition", ""),
                "effective_status": node.get("effective_status", "current"),
                "source": node.get("source"),
                "usage": node.get("usage", 0),
                "class_ids": node.get("class_ids", []),
            }
            for node in selected
        ]
        open_clarifications = self.service.list_clarifications(
            owner, status="open", limit=50, principal=principal
        )
        return {
            "owner_id": feed.get("owner_id"),
            "governance": self.service.config.governance,
            "semantics_available": semantics_available,
            "handoff": handoff,
            "handoff_present": handoff is not None,
            "language": feed,
            "terms": terms,
            "terms_total": total_terms,
            "terms_offset": term_offset,
            "terms_limit": term_limit,
            "terms_truncated": term_offset + len(selected) < total_terms,
            "taxonomy": grid.get("taxonomy", []),
            "open_clarifications": open_clarifications,
            "client_id": feed.get("client_id"),
        }

    def grid(
        self,
        owner: Any,
        *,
        scope: str = "human",
        model: str | None = None,
    ) -> dict[str, Any]:
        view = self.service.resolve_view(owner, scope, model)
        if not view.ids:
            return {
                "width": 1,
                "height": 1,
                "capacity": 1,
                "count": 0,
                "empty": 1,
                "projection": "pca2",
                "nodes": [],
                "taxonomy": [],
                "lexicons": [],
            }
        conn = self.db.connection()
        rows = self._view_terms(conn, view)
        if not rows:
            return {
                "width": 1,
                "height": 1,
                "capacity": 1,
                "count": 0,
                "empty": 1,
                "projection": "pca2",
                "nodes": [],
                "taxonomy": [],
                "lexicons": [self._lexicon_ref(ref) for ref in view.lexicons],
            }
        term_ids = [int(row["id"]) for row in rows]
        senses = self._senses_for_terms(conn, term_ids)
        sense_by_term: dict[int, list[sqlite3.Row]] = {}
        for row in senses:
            sense_by_term.setdefault(int(row["term_id"]), []).append(row)
        aggregated: dict[str, dict[str, Any]] = {}
        for row in rows:
            term_id = int(row["id"])
            weight = float(view.weights.get(str(row["lexicon_id"]), 1.0))
            lane_vector = self._term_vector(sense_by_term.get(term_id, []))
            if lane_vector is None:
                continue
            entry = aggregated.setdefault(
                str(row["norm"]),
                {
                    "id": str(row["norm"]),
                    "norm": str(row["norm"]),
                    "term": str(row["display"]),
                    "vector": np.zeros(lane_vector.size, dtype=np.float64),
                    "weight": 0.0,
                    "usage": 0,
                    "last_seen": None,
                    "lexicons": [],
                    "term_ids": [],
                    "definitions": [],
                    "approved_definitions": [],
                    "provisional": True,
                },
            )
            entry["vector"] += lane_vector.astype(np.float64) * weight
            entry["weight"] += weight
            entry["usage"] += int(row["usage"] or 0)
            if row["last_seen"] and (
                entry["last_seen"] is None or row["last_seen"] > entry["last_seen"]
            ):
                entry["last_seen"] = row["last_seen"]
            entry["lexicons"].append(str(row["lexicon_id"]))
            entry["term_ids"].append(term_id)
            dominant = self._dominant_sense(sense_by_term.get(term_id, []))
            if dominant is not None:
                entry["definitions"].append(
                    (weight, str(dominant["definition"]), str(dominant["source"]))
                )
                if str(dominant["source"]) != "surface":
                    entry["provisional"] = False
                if dominant["approved_revision_id"] is not None:
                    entry["approved_definitions"].append(
                        (
                            weight,
                            str(dominant["approved_definition"] or ""),
                            str(dominant["source"]),
                        )
                    )
            if weight > 0 and entry["weight"] <= weight:
                entry["term"] = str(row["display"])
        points = []
        for entry in aggregated.values():
            if entry["weight"] <= 0:
                continue
            vector = entry["vector"] / entry["weight"]
            definition = ""
            if entry["definitions"]:
                definition = max(
                    entry["definitions"],
                    key=lambda item: (item[2] != "surface", item[0]),
                )[1]
            approved_definition = ""
            if entry["approved_definitions"]:
                approved_definition = max(
                    entry["approved_definitions"],
                    key=lambda item: (item[2] != "surface", item[0]),
                )[1]
            governance = self.service.config.governance
            if governance == "steward" and approved_definition:
                effective_definition = approved_definition
                effective_status = "approved"
            else:
                effective_definition = definition
                effective_status = (
                    "current" if governance == "current" else "proposal"
                )
            if entry["provisional"]:
                effective_status = "provisional"
            points.append(
                {
                    "id": entry["id"],
                    "norm": entry["norm"],
                    "term": entry["term"],
                    "definition": definition,
                    "effective_definition": effective_definition,
                    "effective_status": effective_status,
                    "approved": bool(approved_definition),
                    "approved_definition": approved_definition,
                    "provisional": entry["provisional"],
                    "usage": entry["usage"],
                    "last_seen": entry["last_seen"],
                    "lexicons": entry["lexicons"],
                    "term_ids": entry["term_ids"],
                    "vector": vector,
                }
            )
        result = build_grid(points)
        term_to_node = {
            int(term_id): entry["id"]
            for entry in aggregated.values()
            for term_id in entry["term_ids"]
        }
        overlay = taxonomy_overlay(conn, view.owner_id, term_to_node)
        for node in result["nodes"]:
            node.pop("vector", None)
            node["class_ids"] = overlay["by_node"].get(str(node["id"]), [])
        result["lexicons"] = [self._lexicon_ref(ref) for ref in view.lexicons]
        result["governance"] = self.service.config.governance
        result["taxonomy"] = overlay["classes"]
        return result

    def _view_terms(
        self, conn: sqlite3.Connection, view: LexiconView
    ) -> list[sqlite3.Row]:
        rows: list[sqlite3.Row] = []
        for chunk in _chunks(view.ids, 300):
            placeholders = _placeholders(len(chunk))
            found = conn.execute(
                "SELECT t.id, t.norm, t.display, t.lexicon_id, ts.count AS usage, "
                "ts.first_seen, ts.last_seen "
                "FROM terms t LEFT JOIN term_stats ts ON ts.term_id = t.id "
                f"WHERE t.lexicon_id IN ({placeholders})",
                chunk,
            ).fetchall()
            rows.extend(found)
        return rows

    def _term_vector(self, senses: Sequence[sqlite3.Row]) -> np.ndarray | None:
        rows = senses
        if not rows:
            return None
        scores = []
        for row in rows:
            if str(row["source"]) == "surface":
                weight = 0.15
            else:
                weight = float(row["usage_count"] or 0) + max(
                    0.05, float(row["confidence"] or 0.0) * 0.2
                )
            scores.append((max(weight, 0.01), row))
        total = sum(weight for weight, _ in scores)
        if total <= 0:
            return None
        vector = np.zeros(len(scores[0][1]["definition_vector"]) // 4, dtype=np.float64)
        for weight, row in scores:
            blob = row["definition_vector"]
            item = np.frombuffer(blob, dtype=np.float32).astype(np.float64)
            vector += item * weight
        vector /= total
        norm = float(np.linalg.norm(vector))
        if norm == 0:
            return None
        return vector / norm


def _page(limit: Any, offset: Any) -> tuple[int, int]:
    try:
        limit_value = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValidationError("limit must be an integer") from exc
    try:
        offset_value = int(offset)
    except (TypeError, ValueError) as exc:
        raise ValidationError("offset must be an integer") from exc
    if not 1 <= limit_value <= 200:
        raise ValidationError("limit must be between 1 and 200")
    if not 0 <= offset_value <= 100_000:
        raise ValidationError("offset must be non-negative")
    return limit_value, offset_value


def _normalized_entropy(counts: Sequence[int]) -> float:
    total = sum(max(0, int(count)) for count in counts)
    if total <= 0 or len(counts) < 2:
        return 0.0
    entropy = 0.0
    for count in counts:
        count = max(0, int(count))
        if count:
            probability = count / total
            entropy -= probability * math.log2(probability)
    return entropy / math.log2(len(counts))


def _merge_activities(activities: Sequence[dict[str, Any]]) -> dict[str, Any]:
    if not activities:
        return {
            "total": 0,
            "first_seen": None,
            "last_seen": None,
            "recent": 0,
            "prior": 0,
            "velocity": 1.0,
            "spark": [],
        }
    spark: dict[str, int] = {}
    for activity in activities:
        for point in activity.get("spark", []):
            day = str(point.get("day"))
            spark[day] = spark.get(day, 0) + int(point.get("count", 0))
    total = sum(int(activity.get("total", 0)) for activity in activities)
    recent = sum(int(activity.get("recent", 0)) for activity in activities)
    prior = sum(int(activity.get("prior", 0)) for activity in activities)
    first_seen = [value for value in (activity.get("first_seen") for activity in activities) if value]
    last_seen = [value for value in (activity.get("last_seen") for activity in activities) if value]
    return {
        "total": total,
        "first_seen": min(first_seen) if first_seen else None,
        "last_seen": max(last_seen) if last_seen else None,
        "recent": recent,
        "prior": prior,
        "velocity": round((recent + 1) / (prior + 1), 3),
        "spark": [{"day": day, "count": spark[day]} for day in sorted(spark)],
    }


def _merge_lanes(
    norm: str, lanes: Sequence[dict[str, Any]], *, governance: str = "current"
) -> dict[str, Any]:
    matched = [lane for lane in lanes if lane.get("matched")]
    display = (
        matched[0]
        if matched
        else max(lanes, key=lambda lane: (lane["weight"], lane["usage"], lane["term"]))
    )
    defined = [lane for lane in lanes if not lane["provisional"]]
    if matched and not matched[0]["provisional"]:
        meaning = matched[0]
    else:
        meaning = max(defined, key=lambda lane: (lane["weight"], lane["usage"])) if defined else display
    approved_definitions = sorted(
        (
            {
                **entry,
                "lexicon_id": lane["lexicon_id"],
                "lexicon_kind": lane["lexicon_kind"],
                "model": lane["model"],
                "term": lane["term"],
                "weight": lane["weight"],
            }
            for lane in lanes
            for entry in lane.get("approved_senses", [])
        ),
        key=lambda entry: (
            -float(entry.get("weight", 0.0)),
            -int(entry.get("usage_count", 0)),
            str(entry.get("lexicon_id", "")),
            int(entry.get("sense_id", 0)),
        ),
    )
    if governance == "steward" and approved_definitions:
        effective_definition = str(approved_definitions[0]["definition"])
        effective_revision_id = approved_definitions[0].get("revision_id")
        effective_status = "approved"
    else:
        effective_definition = str(
            meaning.get("effective_definition", meaning["definition"])
        )
        effective_revision_id = meaning.get("effective_revision_id")
        effective_status = str(
            meaning.get("effective_status", "current")
        )
    return {
        "norm": norm,
        "term_id": display["term_id"],
        "lexicon_id": display["lexicon_id"],
        "term": display["term"],
        "sense_id": meaning.get("sense_id"),
        "definition": meaning["definition"],
        "effective_definition": effective_definition,
        "effective_revision_id": effective_revision_id,
        "effective_status": effective_status,
        "source": meaning["source"],
        "confidence": meaning["confidence"],
        "measured_confidence": meaning.get("measured_confidence", meaning["confidence"]),
        "provisional": meaning["provisional"],
        "approved": bool(approved_definitions),
        "approved_definition": (
            approved_definitions[0]["definition"] if approved_definitions else ""
        ),
        "approved_stale": bool(
            approved_definitions and approved_definitions[0].get("stale")
        ),
        "approved_definitions": approved_definitions,
        "usage": sum(int(lane["usage"]) for lane in lanes),
        "sense_count": sum(int(lane["sense_count"]) for lane in lanes),
        "last_seen": max(
            (lane["last_seen"] for lane in lanes if lane["last_seen"] is not None),
            default=None,
        ),
        "first_seen": min(
            (lane["first_seen"] for lane in lanes if lane["first_seen"] is not None),
            default=None,
        ),
        "activity": _merge_activities([lane["activity"] for lane in lanes]),
        "lanes": lanes,
    }


def _page_result(
    items: list[dict[str, Any]],
    total: int,
    limit: int,
    offset: int,
    view: LexiconView,
) -> dict[str, Any]:
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
        "lexicons": [
            {
                "id": row.id,
                "owner_id": row.owner_id,
                "kind": row.kind,
                "model": row.model,
                "label": row.label,
                "weight": row.weight,
            }
            for row in view.lexicons
        ],
    }
