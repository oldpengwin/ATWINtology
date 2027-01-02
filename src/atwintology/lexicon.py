"""The lexicon engine: observations, senses, provenance, and clarification."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Iterable, Sequence

import numpy as np

from .config import Config
from .db import Database
from .errors import (
    AtwintologyError,
    ConflictError,
    ForbiddenError,
    LanguageSyncRequired,
    LeaseLost,
    ModelOutputError,
    NotFoundError,
    PayloadTooLarge,
    ProviderUnavailable,
    SemanticUnavailable,
    StorageBusy,
    StorageError,
    TermContention,
    ValidationError,
    ValidationFailedError,
)
from .providers import ModelGateway
from .timeutil import minute_token, now_ms, parse_timestamp
from .tokenize import (
    STOPWORDS,
    content_tokens,
    definitions_contradict,
    normalize_surface,
    normalize_term,
    has_control,
    sentence_context,
    validate_observation_text,
)

OWNER_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
OBSERVATION_SOURCES = frozenset(
    {"chat", "code", "doc", "manual", "import", "api", "other", "demo"}
)
EXTERNAL_DEFINITION_SOURCES = frozenset({"manual", "agent", "import"})
MAX_HANDOFF_STATE_BYTES = 65_536


def _check_definition_source(principal: "Principal | None", source: str) -> None:
    """A credential may not forge the provenance of the lane it is writing."""
    if principal is None or principal.is_master:
        return
    if principal.kind == "agent" and source not in {"agent", "llm"}:
        raise ForbiddenError("An agent credential cannot label a definition as manual or imported")
    if principal.kind == "human" and source not in {"manual", "import"}:
        raise ForbiddenError("A human credential cannot label a definition as agent-written")


def _check_observation_source(principal: "Principal | None", source: str) -> None:
    """An observation source is provenance too; an agent cannot claim the person's or a seed's."""
    if principal is None or principal.is_master:
        return
    if principal.kind == "agent" and source in {"manual", "import", "demo"}:
        raise ForbiddenError(
            "An agent credential cannot label an observation as manual, imported, or demo"
        )


def _ensure_credential_active(conn: sqlite3.Connection, principal: "Principal | None") -> None:
    """Recheck revocation inside the write transaction, not only at request/queue entry."""
    if principal is None or principal.is_master or not principal.credential_id:
        return
    row = conn.execute(
        "SELECT revoked_at FROM credentials WHERE id = ?",
        (principal.credential_id,),
    ).fetchone()
    if row is None or row["revoked_at"] is not None:
        raise ForbiddenError("The credential for this write is no longer active")


EXTRACTION_TEXT_LIMIT = 8_000
MAX_DEFINITIONS = 64
MAX_OPEN_CLARIFICATIONS = 250
MAX_NOTE_CHARS = 500
MAX_OCCURRENCE_TERMS = 512
LANGUAGE_ACT_KINDS = frozenset({"propose", "challenge", "confirm", "defer", "clarify"})
MAX_LANGUAGE_CLIENT = 128
MAX_LANGUAGE_LIMIT = 500
MAX_LANGUAGE_REQUEST_KEY = 128


@dataclass(frozen=True)
class LexiconRef:
    id: str
    owner_id: str
    kind: str
    model: str | None
    label: str
    weight: float


@dataclass(frozen=True)
class LexiconView:
    owner_id: str
    scope: str
    model: str | None
    lexicons: tuple[LexiconRef, ...]

    @property
    def ids(self) -> list[str]:
        return [item.id for item in self.lexicons]

    @property
    def weights(self) -> dict[str, float]:
        return {item.id: item.weight for item in self.lexicons}


@dataclass(frozen=True)
class Principal:
    kind: str
    owner_id: str | None
    model: str | None
    credential_id: str | None = None

    @property
    def is_master(self) -> bool:
        return self.kind == "master"


@dataclass
class _Definition:
    term: str
    term_norm: str
    term_display: str
    definition: str
    confidence: float
    source: str
    model: str | None
    note: str | None = None


@dataclass
class _Occurrence:
    norm: str
    display: str
    count: int
    context: str
    surface_counts: dict[str, int]


@dataclass
class _ClarificationCache:
    last_seq: int
    ids: np.ndarray
    term_ids: np.ndarray
    displays: list[str]
    definitions: list[str]
    vectors: np.ndarray
    positions: dict[int, int]
    count: int
    capacity: int


def _validate_owner(owner: Any) -> str:
    if not isinstance(owner, str):
        raise ValidationError("owner must be a string")
    value = owner.strip().lower()
    if not OWNER_RE.fullmatch(value):
        raise ValidationError(
            "owner must be 1-64 lowercase letters, digits, dot, dash, or underscore",
            hint="Example: alice, me, team-research",
        )
    return value


def _validate_model(model: Any) -> str:
    if not isinstance(model, str):
        raise ValidationError("model must be a string for an agent author")
    value = model.strip()
    if not value or len(value) > 120:
        raise ValidationError("model must be 1-120 characters")
    if has_control(value):
        raise ValidationError("model contains a control character")
    return value


def _validate_label(label: Any, field: str = "label") -> str:
    if not isinstance(label, str):
        raise ValidationError(f"{field} must be a string")
    value = unicodedata.normalize("NFC", label).strip()
    if not value or len(value) > 80:
        raise ValidationError(f"{field} must be 1-80 characters")
    if has_control(value):
        raise ValidationError(f"{field} must not contain control characters or newlines")
    return value


def _label_for(owner: str) -> str:
    cleaned = owner.replace("_", " ").replace("-", " ").replace(".", " ").strip()
    return " ".join(part[:1].upper() + part[1:] for part in cleaned.split()) or owner


def _code_field(
    value: Any, field: str, default: str, allowed: set[str] | frozenset[str] | None = None
) -> str:
    if value is None or value == "":
        value = default
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    normalized = value.strip().lower()
    if not CODE_RE.fullmatch(normalized):
        raise ValidationError(f"{field} must be a short lowercase code")
    if allowed is not None and normalized not in allowed:
        raise ValidationError(f"{field} must be one of: {', '.join(sorted(allowed))}")
    return normalized


def _text_field(value: Any, field: str, default: str, *, max_chars: int) -> str:
    if value is None or value == "":
        return default
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    cleaned = unicodedata.normalize("NFC", value).strip()
    if len(cleaned) > max_chars:
        raise ValidationError(f"{field} is longer than {max_chars} characters")
    if has_control(cleaned):
        raise ValidationError(f"{field} contains a control character")
    return cleaned or default


def _clean_definition(value: Any) -> str:
    if not isinstance(value, str):
        raise ValidationError("definition must be a string")
    if has_control(value, allow_whitespace=True):
        raise ValidationError("definition contains a control character")
    cleaned = unicodedata.normalize("NFC", value)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) < 2:
        raise ValidationError("definition is too short")
    if len(cleaned) > 1_000:
        raise ValidationError("definition is longer than 1000 characters")
    return cleaned


def _confidence(value: Any, default: float = 0.85) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValidationError("confidence must be a number between 0 and 1")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("confidence must be a number between 0 and 1") from exc
    if not 0.0 <= number <= 1.0:
        raise ValidationError("confidence must be between 0 and 1")
    return number


def _metadata(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValidationError("metadata must be an object")
    try:
        encoded = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValidationError("metadata must be JSON serializable") from exc
    if len(encoded) > 3_000:
        raise ValidationError("metadata is larger than 3000 characters")
    return value


def _pack(vector: Sequence[float] | np.ndarray) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


def _last_row_id(cursor: sqlite3.Cursor) -> int:
    row_id = cursor.lastrowid
    if row_id is None:
        raise StorageError("The database did not return an inserted row id")
    return int(row_id)


def _read_vector(blob: bytes | None, dim: int) -> np.ndarray:
    if blob is None:
        return np.zeros(dim, dtype=np.float32)
    expected_bytes = dim * 4
    if len(blob) != expected_bytes:
        raise StorageError(
            f"Stored vector blob size ({len(blob)} bytes) does not match expected dimension ({dim})"
        )
    array = np.frombuffer(blob, dtype=np.float32)
    return array.astype(np.float32, copy=False)


_unpack = _read_vector


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    if a.size == 0 or b.size == 0:
        return 0.0
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denominator == 0.0:
        return 0.0
    return float(np.dot(a, b) / denominator)


def _chunks(values: Sequence[Any], size: int = 400) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


@lru_cache(maxsize=4096)
def _phrase_pattern(norm: str) -> re.Pattern[str]:
    return re.compile(
        r"(?<!\w)" + re.escape(norm).replace(r"\ ", r"\s+") + r"(?!\w)",
        re.IGNORECASE,
    )


class LexiconService:
    """Owns all lexicon operations. Providers and time are injected."""

    def __init__(
        self,
        config: Config,
        *,
        db: Database | None = None,
        models: ModelGateway | None = None,
        embedder: Any | None = None,
        chat: Any | None = None,
        clock: Callable[[], int] | None = None,
        reconfigure_embedding: bool = False,
    ) -> None:
        config.ensure_home()
        self.config = config
        self.db = db or Database(config.db_path)
        self.db.initialize()
        self._embedding_reconfigure = reconfigure_embedding
        self.models = models or ModelGateway(self.db, config, embedder=embedder, chat=chat)
        self.models.initialize(reconfigure=reconfigure_embedding)
        self._clock = clock or now_ms
        self._credential_seen: dict[str, int] = {}
        self._credential_seen_lock = threading.Lock()
        self._clarify_lock = threading.RLock()
        self._clarify_cache: dict[str, _ClarificationCache] = {}
        self._phrase_lock = threading.Lock()
        self._phrase_cache: dict[str, tuple[int, dict[str, list[str]]]] = {}
        if self.db.meta_get("calibration") is None:
            self._compute_calibration()

    # -- views and identities ---------------------------------------------------

    def resolve_view(
        self,
        owner: Any,
        scope: str = "human",
        model: Any = None,
        *,
        create: bool = False,
        principal: Principal | None = None,
    ) -> LexiconView:
        owner_id = _validate_owner(owner)
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        scope = str(scope or "human").lower()
        if scope not in {"human", "agent", "collated"}:
            raise ValidationError("scope must be human, agent, or collated")
        model_value = _validate_model(model) if model else None
        conn = self.db.connection()
        if scope == "collated":
            if create:
                raise ValidationError("collated views are read-only")
            return self._collated_view(conn, owner_id, model_value)
        if scope == "human":
            if model_value:
                raise ValidationError("model is only valid for an agent lexicon")
            if create:
                with self.db.transaction():
                    self._ensure_owner(conn, owner_id, None)
                    self._ensure_lexicon(conn, owner_id, "human", None)
            return self._single_view(conn, owner_id, "human", None)
        if not model_value:
            raise ValidationError("an agent view requires a model")
        if create:
            with self.db.transaction():
                self._ensure_owner(conn, owner_id, None)
                self._ensure_lexicon(conn, owner_id, "agent", model_value)
        return self._single_view(conn, owner_id, "agent", model_value)

    def _single_view(
        self, conn: sqlite3.Connection, owner_id: str, kind: str, model: str | None
    ) -> LexiconView:
        lexicon_id = self._lexicon_id(owner_id, kind, model)
        row = conn.execute(
            "SELECT id, owner_id, kind, model, label FROM lexicons WHERE id = ?", (lexicon_id,)
        ).fetchone()
        refs: list[LexiconRef] = []
        if row is not None:
            refs.append(
                LexiconRef(
                    id=str(row["id"]),
                    owner_id=str(row["owner_id"]),
                    kind=str(row["kind"]),
                    model=str(row["model"]) if row["model"] is not None else None,
                    label=str(row["label"]),
                    weight=1.0,
                )
            )
        return LexiconView(owner_id, "agent" if kind == "agent" else "human", model, tuple(refs))

    def _collated_view(
        self, conn: sqlite3.Connection, owner_id: str, model: str | None
    ) -> LexiconView:
        refs: list[LexiconRef] = []
        human = conn.execute(
            "SELECT id, owner_id, kind, model, label FROM lexicons "
            "WHERE owner_id = ? AND kind = 'human'",
            (owner_id,),
        ).fetchone()
        if human is not None:
            refs.append(
                LexiconRef(
                    str(human["id"]),
                    str(human["owner_id"]),
                    "human",
                    None,
                    str(human["label"]),
                    0.65,
                )
            )
        rows = conn.execute(
            "SELECT id, owner_id, kind, model, label FROM lexicons "
            "WHERE owner_id = ? AND kind = 'agent' ORDER BY created_at, id",
            (owner_id,),
        ).fetchall()
        if model is not None:
            rows = [row for row in rows if str(row["model"]) == model]
            if not rows:
                raise NotFoundError("That agent lexicon does not exist for this owner")
        weights = 0.35 / len(rows) if rows else 0.0
        for row in rows:
            refs.append(
                LexiconRef(
                    str(row["id"]),
                    str(row["owner_id"]),
                    "agent",
                    str(row["model"]),
                    str(row["label"]),
                    weights,
                )
            )
        if not refs:
            return LexiconView(owner_id, "collated", model, ())
        if len(refs) == 1:
            only = refs[0]
            refs[0] = LexiconRef(
                only.id, only.owner_id, only.kind, only.model, only.label, 1.0
            )
        return LexiconView(owner_id, "collated", model, tuple(refs))

    def _lexicon_id(self, owner_id: str, kind: str, model: str | None) -> str:
        return f"human:{owner_id}" if kind == "human" else f"agent:{owner_id}:{model}"

    def _ensure_owner(
        self, conn: sqlite3.Connection, owner_id: str, label: str | None
    ) -> None:
        conn.execute(
            "INSERT OR IGNORE INTO owners (id, label, created_at) VALUES (?, ?, ?)",
            (owner_id, label or _label_for(owner_id), self._clock()),
        )

    def _ensure_lexicon(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        kind: str,
        model: str | None,
    ) -> str:
        lexicon_id = self._lexicon_id(owner_id, kind, model)
        existing = conn.execute(
            "SELECT id FROM lexicons WHERE id = ?", (lexicon_id,)
        ).fetchone()
        owner = conn.execute("SELECT label FROM owners WHERE id = ?", (owner_id,)).fetchone()
        owner_label = str(owner["label"]) if owner is not None else _label_for(owner_id)
        label = owner_label if kind == "human" else f"{owner_label} · {model}"
        now = self._clock()
        if existing is None:
            conn.execute(
                "INSERT INTO lexicons (id, owner_id, kind, model, label, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (lexicon_id, owner_id, kind, model, label, now, now),
            )
        return lexicon_id

    def list_owners(self) -> list[dict[str, Any]]:
        rows = self.db.connection().execute(
            "SELECT o.id, o.label, o.created_at, "
            "(SELECT COUNT(*) FROM lexicons l WHERE l.owner_id = o.id) AS lexicons, "
            "(SELECT COUNT(*) FROM terms t JOIN lexicons l ON l.id = t.lexicon_id "
            " WHERE l.owner_id = o.id) AS terms, "
            "(SELECT COUNT(*) FROM senses s JOIN terms t ON t.id = s.term_id "
            " JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = o.id) AS senses, "
            "(SELECT COUNT(*) FROM observations ob WHERE ob.owner_id = o.id) AS observations "
            "FROM owners o ORDER BY o.created_at, o.id"
        ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "label": str(row["label"]),
                "created_at": int(row["created_at"]),
                "lexicons": int(row["lexicons"]),
                "terms": int(row["terms"]),
                "senses": int(row["senses"]),
                "observations": int(row["observations"]),
            }
            for row in rows
        ]

    def create_owner(
        self,
        owner: Any,
        *,
        label: Any = None,
        principal: Principal | None = None,
    ) -> dict[str, Any]:
        if principal is not None and not principal.is_master:
            raise ForbiddenError("Only the master credential may create an owner")
        owner_id = _validate_owner(owner)
        label_value = _validate_label(label, "owner label") if label not in (None, "") else None
        now = self._clock()
        with self.db.transaction():
            conn = self.db.connection()
            existing = conn.execute(
                "SELECT id, label FROM owners WHERE id = ?", (owner_id,)
            ).fetchone()
            created = existing is None
            if created:
                conn.execute(
                    "INSERT INTO owners (id, label, created_at) VALUES (?, ?, ?)",
                    (owner_id, label_value or _label_for(owner_id), now),
                )
            elif label_value is not None and str(existing["label"]) != label_value:
                conn.execute(
                    "UPDATE owners SET label = ? WHERE id = ?", (label_value, owner_id)
                )
            self._ensure_lexicon(conn, owner_id, "human", None)
            self.db.bump_epoch()
        rows = self.list_lexicons(owner_id)
        return {"owner_id": owner_id, "created": created, "lexicons": rows}

    def list_lexicons(self, owner: Any, *, principal: Principal | None = None) -> list[dict[str, Any]]:
        owner_id = _validate_owner(owner)
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        rows = self.db.connection().execute(
            "SELECT l.id, l.kind, l.model, l.label, l.created_at, l.updated_at, "
            "(SELECT COUNT(*) FROM terms t WHERE t.lexicon_id = l.id) AS terms, "
            "(SELECT COUNT(*) FROM senses s JOIN terms t ON t.id = s.term_id "
            " WHERE t.lexicon_id = l.id) AS senses, "
            "(SELECT COUNT(*) FROM observations ob WHERE ob.lexicon_id = l.id) AS observations "
            "FROM lexicons l WHERE l.owner_id = ? ORDER BY l.kind, l.created_at, l.id",
            (owner_id,),
        ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "owner_id": owner_id,
                "kind": str(row["kind"]),
                "model": str(row["model"]) if row["model"] is not None else None,
                "label": str(row["label"]),
                "terms": int(row["terms"]),
                "senses": int(row["senses"]),
                "observations": int(row["observations"]),
                "created_at": int(row["created_at"]),
                "updated_at": int(row["updated_at"]),
            }
            for row in rows
        ]

    def inbox_item(
        self, inbox_id: Any, *, principal: Principal | None = None
    ) -> dict[str, Any]:
        value = _text_field(inbox_id, "inbox_id", "", max_chars=64)
        if not value:
            raise ValidationError("inbox_id is required")
        row = self.db.connection().execute(
            "SELECT id, owner_id, lexicon_id, request_key, status, created_at, started_at, "
            "finished_at, available_at, attempts, error FROM inbox WHERE id = ?",
            (value,),
        ).fetchone()
        if row is None:
            raise NotFoundError("That inbox item does not exist")
        if principal is not None and not principal.is_master and principal.owner_id != str(
            row["owner_id"]
        ):
            raise ForbiddenError("This credential can only read its own owner's queue")
        error = None
        if row["error"]:
            try:
                error = json.loads(str(row["error"]))
            except (TypeError, ValueError):
                error = {"code": "unknown_error", "message": "The stored error is not JSON"}
        return {
            "id": str(row["id"]),
            "owner_id": str(row["owner_id"]),
            "lexicon_id": str(row["lexicon_id"]),
            "request_key": str(row["request_key"]) if row["request_key"] else None,
            "status": str(row["status"]),
            "created_at": int(row["created_at"]),
            "started_at": int(row["started_at"]) if row["started_at"] is not None else None,
            "finished_at": int(row["finished_at"]) if row["finished_at"] is not None else None,
            "available_at": int(row["available_at"] or 0),
            "attempts": int(row["attempts"] or 0),
            "error": error,
        }

    def _compute_calibration(self) -> dict[str, Any]:
        spec = self.models.spec
        rows = self.db.connection().execute(
            "SELECT definition_vector FROM senses "
            "WHERE source != 'surface' ORDER BY id LIMIT 256"
        ).fetchall()
        baseline = None
        measured = False
        if len(rows) >= 2:
            matrix = np.stack(
                [
                    np.frombuffer(row["definition_vector"], dtype=np.float32)
                    for row in rows
                ]
            ).astype(np.float32, copy=False)
            norms = np.linalg.norm(matrix, axis=1)
            norms[norms == 0] = 1.0
            matrix = matrix / norms[:, None]
            similarities = matrix @ matrix.T
            upper = np.triu_indices(len(rows), k=1)
            values = similarities[upper]
            baseline = {
                "pairs": int(values.size),
                "p50": round(float(np.percentile(values, 50)), 4),
                "p90": round(float(np.percentile(values, 90)), 4),
                "p99": round(float(np.percentile(values, 99)), 4),
            }
            measured = True
        payload = {
            "embedding_provider": spec.provider,
            "embedding_model": spec.model,
            "embedding_dim": spec.dim,
            "configured": {
                "sense_merge": self.config.sense_merge,
                "sense_assign_min": self.config.sense_assign_min,
                "sense_margin_min": self.config.sense_margin_min,
                "clarify_min": self.config.clarify_min,
                "translation_min": self.config.translation_min,
                "retrieval_min": self.config.retrieval_min,
            },
            "baseline": baseline,
            "measured": measured,
            "note": (
                "The baseline is a deterministic 256-definition sample of current "
                "vector pairs; the thresholds remain configured, not learned."
            ),
        }
        self.db.meta_set("calibration", json.dumps(payload, ensure_ascii=False))
        return payload

    def calibration(self) -> dict[str, Any]:
        spec = self.models.spec
        raw = self.db.meta_get("calibration")
        stored: dict[str, Any] = {}
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    stored = parsed
            except (TypeError, ValueError):
                stored = {}
        if not stored.get("measured"):
            count = int(
                self.db.connection().execute(
                    "SELECT COUNT(*) FROM senses WHERE source != 'surface'"
                ).fetchone()[0]
            )
            if count >= 2:
                stored = self._compute_calibration()
        return {
            "embedding_provider": spec.provider,
            "embedding_model": spec.model,
            "embedding_dim": spec.dim,
            "configured": {
                "sense_merge": self.config.sense_merge,
                "sense_assign_min": self.config.sense_assign_min,
                "sense_margin_min": self.config.sense_margin_min,
                "clarify_min": self.config.clarify_min,
                "translation_min": self.config.translation_min,
                "retrieval_min": self.config.retrieval_min,
            },
            "baseline": stored.get("baseline"),
            "measured": bool(stored.get("measured")),
            "note": str(stored.get("note") or ""),
        }

    def queue_status(self, *, owner_id: str | None = None) -> dict[str, Any]:
        conn = self.db.connection()
        clauses: list[str] = []
        params: list[Any] = []
        if owner_id is not None:
            owner_value = _validate_owner(owner_id)
            clauses.append("owner_id = ?")
            params.append(owner_value)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        counts = {"pending": 0, "processing": 0, "done": 0, "error": 0}
        for row in conn.execute(
            f"SELECT status, COUNT(*) AS n FROM inbox{where} GROUP BY status", params
        ).fetchall():
            key = str(row["status"])
            if key in counts:
                counts[key] = int(row["n"])
        oldest = conn.execute(
            f"SELECT MIN(created_at) AS at FROM inbox{where}"
            + (" AND" if where else " WHERE")
            + " status = 'pending'",
            params,
        ).fetchone()
        last_done = conn.execute(
            f"SELECT MAX(finished_at) AS at FROM inbox{where}"
            + (" AND" if where else " WHERE")
            + " status = 'done'",
            params,
        ).fetchone()
        now = self._clock()
        oldest_at = int(oldest["at"]) if oldest and oldest["at"] is not None else None
        return {
            "counts": counts,
            "total": sum(counts.values()),
            "oldest_pending_at": oldest_at,
            "oldest_pending_age_ms": max(0, now - oldest_at) if oldest_at else 0,
            "last_finished_at": int(last_done["at"]) if last_done and last_done["at"] else None,
        }

    def status(
        self, *, probe: bool = False, owner_id: str | None = None
    ) -> dict[str, Any]:
        conn = self.db.connection()
        if owner_id is not None:
            owner_value = _validate_owner(owner_id)
            counts = {
                "owners": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM owners WHERE id = ?", (owner_value,)
                    ).fetchone()["n"]
                ),
                "lexicons": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM lexicons WHERE owner_id = ?", (owner_value,)
                    ).fetchone()["n"]
                ),
                "terms": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM terms t JOIN lexicons l "
                        "ON l.id = t.lexicon_id WHERE l.owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "senses": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM senses s JOIN terms t ON t.id = s.term_id "
                        "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "observations": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM observations WHERE owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "open_clarifications": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM clarifications "
                        "WHERE owner_id = ? AND status = 'open'",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "credentials": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM credentials WHERE owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "language_events": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM language_events WHERE owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "language_acts": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM language_acts WHERE owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "agent_cursors": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM agent_cursors WHERE owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
            }
            return {
                "name": "ATWINtology",
                "version": "0.1.0",
                "scope": "owner",
                "counts": counts,
                "models": self.models.status(probe=probe),
                "queue": self.queue_status(owner_id=owner_value),
                "calibration": self.calibration(),
                "language": self.language_status(owner_id=owner_value),
            }

        _ALLOWED_COUNT_TABLES = frozenset(
            {
                "owners",
                "lexicons",
                "terms",
                "senses",
                "observations",
                "credentials",
                "language_events",
                "language_acts",
                "agent_cursors",
            }
        )

        def count(table: str) -> int:
            if table not in _ALLOWED_COUNT_TABLES:
                raise StorageError(f"Invalid table for count: {table}")
            row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
            return int(row["n"])
        open_clarifications = conn.execute(
            "SELECT COUNT(*) AS n FROM clarifications WHERE status = 'open'"
        ).fetchone()
        return {
            "name": "ATWINtology",
            "version": "0.1.0",
            "scope": "global",
            "database": str(self.db.path),
            "counts": {
                "owners": count("owners"),
                "lexicons": count("lexicons"),
                "terms": count("terms"),
                "senses": count("senses"),
                "observations": count("observations"),
                "open_clarifications": int(open_clarifications["n"]),
                "credentials": count("credentials"),
                "language_events": count("language_events"),
                "language_acts": count("language_acts"),
                "agent_cursors": count("agent_cursors"),
            },
            "models": self.models.status(probe=probe),
            "queue": self.queue_status(),
            "calibration": self.calibration(),
            "language": self.language_status(),
            "config": self.config.public(),
        }

    # -- agent language mesh ----------------------------------------------------

    def language_updates(
        self,
        *,
        owner: Any,
        principal: Principal | None = None,
        since: int | None = None,
        client_id: Any = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        self._check_owner_read(principal, owner_id)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValidationError("limit must be an integer")
        if not 1 <= limit <= MAX_LANGUAGE_LIMIT:
            raise ValidationError(f"limit must be between 1 and {MAX_LANGUAGE_LIMIT}")
        client = self._language_client(principal, client_id)
        credential = self._language_credential(principal)
        conn = self.db.connection()
        floor = self._language_floor(conn, owner_id)
        if since is None:
            row = conn.execute(
                "SELECT cursor_seq FROM agent_cursors WHERE credential_id = ? AND client_id = ?",
                (credential, client),
            ).fetchone()
            since_value = int(row["cursor_seq"]) if row is not None else 0
        else:
            if isinstance(since, bool) or not isinstance(since, int) or since < 0:
                raise ValidationError("since must be a non-negative integer sequence")
            since_value = int(since)
        latest = self._language_latest(conn, owner_id)
        rows = conn.execute(
            "SELECT seq, owner_id, lexicon_id, kind, term_id, sense_id, revision_id, "
            "actor_kind, actor_model, actor_credential_id, payload, created_at "
            "FROM language_events WHERE owner_id = ? AND seq > ? ORDER BY seq LIMIT ?",
            (owner_id, since_value, limit + 1),
        ).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        events = [self._language_event(row) for row in rows]
        return {
            "owner_id": owner_id,
            "client_id": client,
            "since": since_value,
            "cursor": events[-1]["seq"] if events else since_value,
            "latest_cursor": latest,
            "min_cursor": floor,
            "has_more": has_more,
            "resync_required": floor > 0 and since_value < floor - 1,
            "events": events,
        }

    def language_ack(
        self,
        *,
        owner: Any,
        cursor: int,
        principal: Principal | None = None,
        client_id: Any = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        self._check_owner_read(principal, owner_id)
        if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
            raise ValidationError("cursor must be a non-negative integer sequence")
        latest = self._language_latest(self.db.connection(), owner_id)
        if cursor > latest:
            raise ValidationError(
                "cursor is ahead of the latest language event",
                hint="Read /api/v1/language/updates and use its latest_cursor.",
            )
        client = self._language_client(principal, client_id)
        credential = self._language_credential(principal)
        now = self._clock()
        with self.db.transaction():
            self.db.connection().execute(
                "INSERT INTO agent_cursors "
                "(credential_id, client_id, owner_id, cursor_seq, last_seen_at, acked_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(credential_id, client_id) DO UPDATE SET "
                "cursor_seq = MAX(agent_cursors.cursor_seq, excluded.cursor_seq), "
                "last_seen_at = excluded.last_seen_at, acked_at = excluded.acked_at, "
                "owner_id = excluded.owner_id",
                (credential, client, owner_id, cursor, now, now),
            )
        stored = self.db.connection().execute(
            "SELECT cursor_seq FROM agent_cursors WHERE credential_id = ? AND client_id = ?",
            (credential, client),
        ).fetchone()
        return {
            "owner_id": owner_id,
            "client_id": client,
            "cursor": int(stored["cursor_seq"]) if stored is not None else cursor,
            "latest_cursor": latest,
        }

    def language_agents(
        self, *, owner: Any, principal: Principal | None = None
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        self._check_owner_read(principal, owner_id)
        latest = self._language_latest(self.db.connection(), owner_id)
        rows = self.db.connection().execute(
            "SELECT ac.credential_id, ac.client_id, ac.cursor_seq, ac.last_seen_at, "
            "ac.acked_at, c.kind, c.model, c.label, c.revoked_at "
            "FROM agent_cursors ac LEFT JOIN credentials c ON c.id = ac.credential_id "
            "WHERE ac.owner_id = ? ORDER BY ac.last_seen_at DESC, ac.client_id",
            (owner_id,),
        ).fetchall()
        agents = []
        for row in rows:
            cursor = int(row["cursor_seq"])
            agents.append(
                {
                    "credential_id": str(row["credential_id"]),
                    "client_id": str(row["client_id"]),
                    "kind": str(row["kind"]) if row["kind"] is not None else None,
                    "model": str(row["model"]) if row["model"] is not None else None,
                    "label": str(row["label"]) if row["label"] is not None else None,
                    "cursor": cursor,
                    "latest_cursor": latest,
                    "lag": max(0, latest - cursor),
                    "last_seen_at": int(row["last_seen_at"]),
                    "acked_at": int(row["acked_at"]) if row["acked_at"] is not None else None,
                    "revoked_at": int(row["revoked_at"]) if row["revoked_at"] is not None else None,
                }
            )
        return {"owner_id": owner_id, "latest_cursor": latest, "agents": agents}

    def language_act(
        self,
        *,
        owner: Any,
        term: Any,
        act: str,
        principal: Principal | None = None,
        sense_id: Any = None,
        text: Any = None,
        to: Any = None,
        reply_to: Any = None,
        request_key: Any = None,
        client_id: Any = None,
        _validate_only: bool = False,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        self._check_owner_read(principal, owner_id)
        kind = str(act or "").lower()
        if kind not in LANGUAGE_ACT_KINDS:
            raise ValidationError(
                "act must be one of: " + ", ".join(sorted(LANGUAGE_ACT_KINDS))
            )
        if not isinstance(term, str) or not term.strip():
            raise ValidationError("term must be a string")
        try:
            norm = normalize_term(term)
        except ValueError as exc:
            raise ValidationError(f"invalid term: {exc}") from exc
        text_value = _clean_note(text) if text is not None else None
        request_value = _text_field(
            request_key, "request_key", "", max_chars=MAX_LANGUAGE_REQUEST_KEY
        ) or None
        reply_value = _text_field(reply_to, "reply_to", "", max_chars=64) or None
        if to is not None and not isinstance(to, dict):
            raise ValidationError("to must be an object with owner, model, or client_id")
        to_value = to if isinstance(to, dict) else {}
        to_owner = _validate_owner(to_value.get("owner") or owner_id)
        if to_owner != owner_id and (principal is None or not principal.is_master):
            raise ForbiddenError("An agent may only address agents of its own owner")
        to_model = _validate_model(to_value.get("model")) if to_value.get("model") else None
        to_client = _text_field(
            to_value.get("client_id"),
            "to.client_id",
            "",
            max_chars=MAX_LANGUAGE_CLIENT,
        ) or None
        selected_sense: int | None = None
        if sense_id is not None:
            try:
                selected_sense = int(sense_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError("sense_id must be an integer") from exc
            if selected_sense <= 0:
                raise ValidationError("sense_id must be positive")
        self.require_agent_sync(owner=owner_id, principal=principal, client_id=client_id)
        now = self._clock()
        transaction = self.db.read_transaction() if _validate_only else self.db.transaction()
        with transaction:
            conn = self.db.connection()
            _ensure_credential_active(conn, principal)
            from_credential = self._language_credential(principal)
            from_kind = "agent" if principal is not None and principal.kind == "agent" else "human"
            from_model = principal.model if from_kind == "agent" and principal is not None else None
            if request_value is not None:
                existing = conn.execute(
                    "SELECT * FROM language_acts WHERE owner_id = ? "
                    "AND from_credential_id = ? AND request_key = ?",
                    (owner_id, from_credential, request_value),
                ).fetchone()
                if existing is not None:
                    return {
                        "id": str(existing["id"]),
                        "event_seq": int(existing["event_seq"]),
                        "cursor": int(existing["event_seq"]),
                        "deduplicated": True,
                        "act": self._language_act_row(existing),
                    }
            if _validate_only:
                from_lexicon_id = self._lexicon_id(owner_id, from_kind, from_model)
            else:
                self._ensure_owner(conn, owner_id, None)
                from_lexicon_id = self._ensure_lexicon(conn, owner_id, from_kind, from_model)
            term_rows = conn.execute(
                "SELECT t.id, t.lexicon_id, t.display, s.id AS sense_id "
                "FROM terms t JOIN lexicons l ON l.id = t.lexicon_id "
                "LEFT JOIN senses s ON s.term_id = t.id "
                "WHERE l.owner_id = ? AND t.norm = ?",
                (owner_id, norm),
            ).fetchall()
            if selected_sense is not None:
                term_rows = [
                    row
                    for row in term_rows
                    if row["sense_id"] is not None and int(row["sense_id"]) == selected_sense
                ]
            if not term_rows:
                raise NotFoundError("That term or sense is not in this owner's lexicons")
            chosen = next(
                (row for row in term_rows if str(row["lexicon_id"]) == from_lexicon_id),
                None,
            )
            if chosen is None:
                chosen = next(
                    (row for row in term_rows if str(row["lexicon_id"]).startswith("human:")),
                    term_rows[0],
                )
            term_id = int(chosen["id"])
            selected_sense = (
                int(chosen["sense_id"]) if chosen["sense_id"] is not None else selected_sense
            )
            if reply_value is not None:
                reply_row = conn.execute(
                    "SELECT id FROM language_acts WHERE id = ? AND owner_id = ?",
                    (reply_value, owner_id),
                ).fetchone()
                if reply_row is None:
                    raise ValidationError("reply_to does not name an act in this owner")
            self._guard_term_contention(
                conn,
                owner_id,
                norm,
                actor_kind=from_kind,
                actor_model=from_model,
                principal=principal,
                now=now,
                can_lock=not _validate_only,
            )
            if _validate_only:
                return {
                    "id": None,
                    "event_seq": None,
                    "cursor": None,
                    "deduplicated": False,
                    "valid": True,
                    "kind": kind,
                    "term": str(chosen["display"]),
                    "term_id": term_id,
                    "sense_id": selected_sense,
                    "to": {
                        "owner": to_owner,
                        "model": to_model,
                        "client_id": to_client,
                    },
                    "from_lexicon_id": from_lexicon_id,
                    "reply_to": reply_value,
                    "request_key": request_value,
                }
            act_id = f"lact_{secrets.token_hex(8)}"
            event_seq = self._emit_language_event(
                conn,
                from_lexicon_id,
                f"act.{kind}",
                term_id=term_id,
                sense_id=selected_sense,
                payload={
                    "act_id": act_id,
                    "act": kind,
                    "to": {
                        "owner": to_owner,
                        "model": to_model,
                        "client_id": to_client,
                    },
                    "term": str(chosen["display"]),
                    "term_id": term_id,
                    "sense_id": selected_sense,
                    "text": text_value,
                    "reply_to": reply_value,
                    "actor": {
                        "kind": from_kind,
                        "model": from_model,
                        "credential_id": from_credential,
                    },
                },
                now=now,
                actor_credential_id=from_credential,
            )
            conn.execute(
                "INSERT INTO language_acts "
                "(id, owner_id, event_seq, from_lexicon_id, from_credential_id, from_kind, "
                "from_model, to_owner_id, to_model, to_client_id, term_id, sense_id, kind, "
                "text, reply_to, request_key, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    act_id,
                    owner_id,
                    event_seq,
                    from_lexicon_id,
                    from_credential,
                    from_kind,
                    from_model,
                    to_owner,
                    to_model,
                    to_client,
                    term_id,
                    selected_sense,
                    kind,
                    text_value,
                    reply_value,
                    request_value,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM language_acts WHERE id = ?", (act_id,)
            ).fetchone()
            if from_kind == "agent" and kind != "challenge":
                if self._is_lead_actor(
                    owner_id, from_kind, from_model, principal
                ):
                    self._record_term_contention(
                        conn,
                        owner_id,
                        norm,
                        actor_kind=from_kind,
                        actor_model=from_model,
                        principal=principal,
                        now=now,
                    )
            else:
                self._record_term_contention(
                    conn,
                    owner_id,
                    norm,
                    actor_kind=from_kind,
                    actor_model=from_model,
                    principal=principal,
                    now=now,
                )
            self.db.bump_epoch()
        return {
            "id": act_id,
            "event_seq": event_seq,
            "cursor": event_seq,
            "deduplicated": False,
            "act": self._language_act_row(row) if row is not None else None,
        }

    def validate_language_act(
        self,
        *,
        owner: Any,
        term: Any,
        act: str,
        principal: Principal | None = None,
        sense_id: Any = None,
        text: Any = None,
        to: Any = None,
        reply_to: Any = None,
        request_key: Any = None,
        client_id: Any = None,
    ) -> dict[str, Any]:
        """Read-only grammar check using the same path as ``language_act``.

        The act is validated, resolved, and sync-checked, but no act/event is
        emitted and no owner/lexicon is auto-created. Policy failures are
        returned as structured issues so a model can correct the act without a
        write; authorization checks for the caller still belong to the boundary.
        """
        actor = self._language_actor(principal)
        try:
            result = self.language_act(
                owner=owner,
                term=term,
                act=act,
                principal=principal,
                sense_id=sense_id,
                text=text,
                to=to,
                reply_to=reply_to,
                request_key=request_key,
                client_id=client_id,
                _validate_only=True,
            )
        except LanguageSyncRequired as exc:
            return self._language_validation_failure(
                owner=owner,
                actor=actor,
                exc=exc,
                current_cursor=exc.latest_cursor,
            )
        except (ValidationError, NotFoundError, ForbiddenError, TermContention) as exc:
            return self._language_validation_failure(
                owner=owner,
                actor=actor,
                exc=exc,
                current_cursor=self._language_cursor(owner),
            )
        owner_id = _validate_owner(owner)
        current_cursor = self._language_latest(self.db.connection(), owner_id)
        if result.get("deduplicated"):
            return {
                "valid": True,
                "read_only": True,
                "deduplicated": True,
                "issues": [],
                "owner": owner_id,
                "actor": actor,
                "current_cursor": current_cursor,
                "resolved": None,
                "existing_act": result.get("act"),
            }
        return {
            "valid": True,
            "read_only": True,
            "deduplicated": False,
            "issues": [],
            "owner": owner_id,
            "actor": actor,
            "current_cursor": current_cursor,
            "resolved": {
                "act": result.get("kind"),
                "term": result.get("term"),
                "term_id": result.get("term_id"),
                "sense_id": result.get("sense_id"),
                "to": result.get("to"),
                "from_lexicon_id": result.get("from_lexicon_id"),
                "reply_to": result.get("reply_to"),
                "request_key": result.get("request_key"),
            },
            "existing_act": None,
        }

    def _lead_model_for_owner(self, owner_id: str) -> str:
        key = f"lead_model:{owner_id}"
        value = self.db.meta_get(key)
        if value is not None:
            return str(value).strip()
        return str(self.config.lead_model or "").strip()

    def set_lead_model(
        self,
        *,
        owner: Any,
        model: Any = None,
        principal: Principal | None = None,
    ) -> dict[str, Any]:
        """Set the owner's tie-breaker lane; empty/None clears it."""
        owner_id = _validate_owner(owner)
        if principal is not None and principal.kind == "agent":
            raise ForbiddenError("An agent credential cannot set the lead lane")
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        model_value = str(model or "").strip()
        if model_value:
            model_value = _validate_model(model_value)
        with self.db.transaction():
            conn = self.db.connection()
            self._ensure_owner(conn, owner_id, None)
            self.db.meta_set(f"lead_model:{owner_id}", model_value)
            self.db.bump_epoch()
        return {"owner_id": owner_id, "lead_model": model_value or None}

    def lead_model(self, owner: Any) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        value = self._lead_model_for_owner(owner_id)
        return {"owner_id": owner_id, "lead_model": value or None}

    def _is_lead_actor(
        self,
        owner_id: str,
        actor_kind: str,
        actor_model: str | None,
        principal: Principal | None,
    ) -> bool:
        if actor_kind != "agent":
            return True
        if principal is not None and (principal.is_master or principal.kind == "human"):
            return True
        lead = self._lead_model_for_owner(owner_id)
        model = (
            principal.model
            if principal is not None and principal.kind == "agent" and principal.model
            else actor_model
        )
        return bool(lead and model and str(model) == lead)

    def _term_ids_for_norm(
        self, conn: sqlite3.Connection, owner_id: str, norm: str
    ) -> list[int]:
        rows = conn.execute(
            "SELECT t.id FROM terms t JOIN lexicons l ON l.id = t.lexicon_id "
            "WHERE l.owner_id = ? AND t.norm = ?",
            (owner_id, norm),
        ).fetchall()
        return [int(row["id"]) for row in rows]

    def _recent_contention(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        norm: str,
        now: int,
        last_cleared: int,
    ) -> tuple[int, int]:
        term_ids = self._term_ids_for_norm(conn, owner_id, norm)
        if not term_ids:
            return 0, 0
        cutoff = max(now - self.config.contention_window * 1000, int(last_cleared or 0))
        count = 0
        actors: set[str] = set()
        for chunk in _chunks(term_ids, 400):
            marks = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT actor_kind, actor_model, actor_credential_id "
                "FROM language_events WHERE owner_id = ? AND term_id IN (" + marks + ") "
                "AND created_at > ? AND created_at >= ? "
                "AND kind IN ('sense.created', 'sense.revised', 'act.challenge') "
                "AND actor_kind = 'agent'",
                (owner_id, *chunk, cutoff, cutoff),
            ).fetchall()
            count += len(rows)
            for row in rows:
                actors.add(
                    str(row["actor_credential_id"])
                    if row["actor_credential_id"] is not None
                    else (
                        str(row["actor_model"])
                        if row["actor_model"] is not None
                        else "open"
                    )
                )
        return count, len(actors)

    def _contention_row(
        self, conn: sqlite3.Connection, owner_id: str, norm: str
    ) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM term_contentions WHERE owner_id = ? AND term_norm = ?",
            (owner_id, norm),
        ).fetchone()

    def _set_term_contention_lock(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        norm: str,
        actor_kind: str,
        actor_model: str | None,
        now: int,
    ) -> int:
        row = self._contention_row(conn, owner_id, norm)
        incidents = int(row["incident_count"]) if row is not None else 0
        previous_incident = (
            int(row["last_incident_at"])
            if row is not None and row["last_incident_at"] is not None
            else None
        )
        reset_after = self.config.contention_window * 1000 * 4
        if previous_incident is None or now - previous_incident > reset_after:
            incidents = 0
        incidents += 1
        base = self.config.contention_cooldown * 1000
        cooldown = min(base * (2 ** min(incidents - 1, 8)), 86_400_000)
        locked_until = now + cooldown
        last_cleared = (
            row["last_cleared_at"]
            if row is not None and row["last_cleared_at"] is not None
            else None
        )
        if row is None:
            conn.execute(
                "INSERT INTO term_contentions "
                "(owner_id, term_norm, locked_until, incident_count, last_incident_at, "
                "last_cleared_at, last_actor_kind, last_actor_model, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    owner_id,
                    norm,
                    locked_until,
                    incidents,
                    now,
                    last_cleared,
                    actor_kind,
                    actor_model,
                    now,
                ),
            )
        else:
            conn.execute(
                "UPDATE term_contentions SET locked_until = ?, incident_count = ?, "
                "last_incident_at = ?, last_actor_kind = ?, last_actor_model = ?, "
                "updated_at = ? WHERE owner_id = ? AND term_norm = ?",
                (
                    locked_until,
                    incidents,
                    now,
                    actor_kind,
                    actor_model,
                    now,
                    owner_id,
                    norm,
                ),
            )
        return locked_until

    def _clear_term_contention(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        norm: str,
        actor_kind: str,
        actor_model: str | None,
        now: int,
    ) -> None:
        row = self._contention_row(conn, owner_id, norm)
        if row is None:
            conn.execute(
                "INSERT INTO term_contentions "
                "(owner_id, term_norm, locked_until, incident_count, last_incident_at, "
                "last_cleared_at, last_actor_kind, last_actor_model, updated_at) "
                "VALUES (?, ?, NULL, 0, NULL, ?, ?, ?, ?)",
                (owner_id, norm, now, actor_kind, actor_model, now),
            )
        else:
            conn.execute(
                "UPDATE term_contentions SET locked_until = NULL, incident_count = 0, "
                "last_incident_at = NULL, last_cleared_at = ?, last_actor_kind = ?, "
                "last_actor_model = ?, updated_at = ? WHERE owner_id = ? AND term_norm = ?",
                (
                    now,
                    actor_kind,
                    actor_model,
                    now,
                    owner_id,
                    norm,
                ),
            )

    def _guard_term_contention(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        norm: str,
        *,
        actor_kind: str,
        actor_model: str | None,
        principal: Principal | None,
        now: int,
        can_lock: bool = True,
    ) -> None:
        if self.config.contention_threshold <= 0:
            return
        if actor_kind != "agent" or self._is_lead_actor(
            owner_id, actor_kind, actor_model, principal
        ):
            return
        lead = self._lead_model_for_owner(owner_id) or None
        row = self._contention_row(conn, owner_id, norm)
        if row is not None and row["locked_until"] is not None:
            locked_until = int(row["locked_until"])
            if locked_until > now:
                raise TermContention(
                    term=norm,
                    retry_after_seconds=(locked_until - now + 999) // 1000,
                    locked_until=locked_until,
                    lead_model=lead,
                )
            return
        if row is not None:
            return
        count, actors = self._recent_contention(conn, owner_id, norm, now, 0)
        if count < self.config.contention_threshold or actors < 2:
            return
        if can_lock:
            locked_until = self._set_term_contention_lock(
                conn, owner_id, norm, actor_kind, actor_model, now
            )
        else:
            locked_until = now + self.config.contention_cooldown * 1000
        raise TermContention(
            term=norm,
            retry_after_seconds=(locked_until - now + 999) // 1000,
            locked_until=locked_until,
            lead_model=lead,
        )

    def _record_term_contention(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        norm: str,
        *,
        actor_kind: str,
        actor_model: str | None,
        principal: Principal | None,
        now: int,
    ) -> None:
        if self.config.contention_threshold <= 0:
            return
        if actor_kind != "agent" or self._is_lead_actor(
            owner_id, actor_kind, actor_model, principal
        ):
            self._clear_term_contention(
                conn, owner_id, norm, actor_kind, actor_model, now
            )
            return
        row = self._contention_row(conn, owner_id, norm)
        last_cleared = (
            int(row["last_cleared_at"])
            if row is not None and row["last_cleared_at"] is not None
            else 0
        )
        count, actors = self._recent_contention(
            conn, owner_id, norm, now, last_cleared
        )
        if count >= self.config.contention_threshold and actors >= 2:
            self._set_term_contention_lock(
                conn, owner_id, norm, actor_kind, actor_model, now
            )

    def create_handoff(
        self,
        *,
        owner: Any,
        state: Any,
        principal: Principal | None = None,
        client_id: Any = None,
        note: Any = None,
    ) -> dict[str, Any]:
        """Store a complete continuation checkpoint for the next agent."""
        owner_id = _validate_owner(owner)
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        if not isinstance(state, dict):
            raise ValidationError("handoff state must be a JSON object")
        note_value = (
            _text_field(note, "note", "", max_chars=500) if note is not None else None
        )
        try:
            encoded = json.dumps(
                state,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                "handoff state must be finite JSON"
            ) from exc
        raw = encoded.encode("utf-8")
        if len(raw) > MAX_HANDOFF_STATE_BYTES:
            raise PayloadTooLarge(
                "handoff state is too large",
                hint=(
                    f"Keep the checkpoint at or below {MAX_HANDOFF_STATE_BYTES} bytes; "
                    "the server stores it whole or refuses it."
                ),
            )
        digest = hashlib.sha256(raw).hexdigest()
        actor = self._language_actor(principal)
        self.require_agent_sync(
            owner=owner_id, principal=principal, client_id=client_id
        )
        now = self._clock()
        with self.db.transaction():
            conn = self.db.connection()
            _ensure_credential_active(conn, principal)
            self._ensure_owner(conn, owner_id, None)
            if actor["kind"] == "agent":
                lexicon_id = self._ensure_lexicon(
                    conn, owner_id, "agent", actor["model"]
                )
            else:
                lexicon_id = self._ensure_lexicon(conn, owner_id, "human", None)
            cursor = conn.execute(
                "INSERT INTO handoffs "
                "(owner_id, lexicon_id, credential_id, client_id, actor_kind, "
                "actor_model, state, state_digest, state_bytes, cursor_seq, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    owner_id,
                    lexicon_id,
                    actor["credential_id"],
                    self._language_client(principal, client_id),
                    actor["kind"],
                    actor["model"],
                    encoded,
                    digest,
                    len(raw),
                    self._language_latest(conn, owner_id),
                    note_value,
                    now,
                ),
            )
            handoff_id = _last_row_id(cursor)
            event_seq = self._emit_language_event(
                conn,
                lexicon_id,
                "handoff.created",
                payload={
                    "handoff_id": handoff_id,
                    "state_digest": digest,
                    "state_bytes": len(raw),
                    "note": note_value,
                },
                now=now,
                actor_kind=actor["kind"],
                actor_model=actor["model"],
                actor_credential_id=actor["credential_id"],
            )
            conn.execute(
                "UPDATE handoffs SET cursor_seq = ? WHERE id = ?",
                (event_seq, handoff_id),
            )
            self.db.bump_epoch()
        return {
            "owner_id": owner_id,
            "handoff_id": handoff_id,
            "state_digest": digest,
            "state_bytes": len(raw),
            "cursor_seq": event_seq,
            "client_id": self._language_client(principal, client_id),
            "created_at": now,
        }

    def latest_handoff(
        self, *, owner: Any, principal: Principal | None = None
    ) -> dict[str, Any] | None:
        owner_id = _validate_owner(owner)
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        row = self.db.connection().execute(
            "SELECT id, owner_id, lexicon_id, credential_id, client_id, actor_kind, "
            "actor_model, state, state_digest, state_bytes, cursor_seq, note, created_at "
            "FROM handoffs WHERE owner_id = ? ORDER BY id DESC LIMIT 1",
            (owner_id,),
        ).fetchone()
        if row is None:
            return None
        raw = str(row["state"])
        raw_bytes = raw.encode("utf-8")
        digest = hashlib.sha256(raw_bytes).hexdigest()
        if (
            digest != str(row["state_digest"])
            or len(raw_bytes) != int(row["state_bytes"])
        ):
            raise StorageError(
                "A stored handoff failed its integrity check",
                hint="Restore from a verified backup and run doctor.",
            )
        try:
            state = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StorageError(
                "A stored handoff is not valid JSON",
                hint="Restore from a verified backup and run doctor.",
            ) from exc
        if not isinstance(state, dict):
            raise StorageError(
                "A stored handoff is not a JSON object",
                hint="Restore from a verified backup and run doctor.",
            )
        return {
            "handoff_id": int(row["id"]),
            "owner_id": str(row["owner_id"]),
            "lexicon_id": str(row["lexicon_id"]),
            "credential_id": row["credential_id"],
            "client_id": row["client_id"],
            "actor_kind": row["actor_kind"],
            "actor_model": row["actor_model"],
            "state": state,
            "state_digest": str(row["state_digest"]),
            "state_bytes": int(row["state_bytes"]),
            "cursor_seq": int(row["cursor_seq"]),
            "note": row["note"],
            "created_at": int(row["created_at"]),
        }

    def _language_actor(self, principal: Principal | None) -> dict[str, Any]:
        if principal is not None and principal.kind == "agent":
            kind = "agent"
            model = principal.model
        else:
            kind = "human"
            model = None
        return {
            "kind": kind,
            "model": model,
            "credential_id": self._language_credential(principal),
        }

    def _language_cursor(self, owner: Any) -> int | None:
        try:
            return self._language_latest(self.db.connection(), _validate_owner(owner))
        except (ValidationError, sqlite3.Error):
            return None

    def _language_validation_failure(
        self,
        *,
        owner: Any,
        actor: dict[str, Any],
        exc: AtwintologyError,
        current_cursor: int | None,
    ) -> dict[str, Any]:
        issue: dict[str, Any] = {
            "code": exc.code,
            "message": exc.message,
            "hint": exc.hint,
        }
        if isinstance(exc, LanguageSyncRequired):
            issue.update(
                {
                    "cursor": exc.cursor,
                    "latest_cursor": exc.latest_cursor,
                    "max_lag": exc.max_lag,
                    "client_id": exc.client_id,
                }
            )
        if isinstance(exc, TermContention):
            issue.update(
                {
                    "term": exc.term,
                    "retry_after_seconds": exc.retry_after_seconds,
                    "locked_until": exc.locked_until,
                    "lead_model": exc.lead_model,
                }
            )
        return {
            "valid": False,
            "read_only": True,
            "deduplicated": False,
            "issues": [issue],
            "owner": str(owner),
            "actor": actor,
            "current_cursor": current_cursor,
            "resolved": None,
            "existing_act": None,
        }

    def language_prune(self, *, owner: Any, keep: int = 10_000) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        if isinstance(keep, bool) or not isinstance(keep, int) or keep < 0:
            raise ValidationError("keep must be a non-negative integer")
        conn = self.db.connection()
        floor = self._language_floor(conn, owner_id)
        with self.db.transaction():
            row = self.db.connection().execute(
                "SELECT seq FROM language_events WHERE owner_id = ? "
                "ORDER BY seq DESC LIMIT 1 OFFSET ?",
                (owner_id, keep),
            ).fetchone()
            if row is None:
                return {"owner_id": owner_id, "deleted": 0, "floor_cursor": floor}
            cutoff = int(row["seq"])
            deleted = self.db.connection().execute(
                "DELETE FROM language_events WHERE owner_id = ? AND seq <= ?",
                (owner_id, cutoff),
            ).rowcount
            new_floor = max(floor, cutoff + 1)
            self.db.meta_set(f"language_floor:{owner_id}", str(new_floor))
        return {
            "owner_id": owner_id,
            "deleted": int(deleted or 0),
            "floor_cursor": new_floor,
        }

    def language_status(self, *, owner_id: str | None = None) -> dict[str, Any]:
        conn = self.db.connection()
        if owner_id is not None:
            owner_value = _validate_owner(owner_id)
            latest = self._language_latest(conn, owner_value)
            return {
                "owner_id": owner_value,
                "latest_cursor": latest,
                "event_count": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM language_events WHERE owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "act_count": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM language_acts WHERE owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "agent_count": int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM agent_cursors WHERE owner_id = ?",
                        (owner_value,),
                    ).fetchone()["n"]
                ),
                "floor_cursor": self._language_floor(conn, owner_value),
                "max_lag": self.config.agent_max_lag,
                "sync_required": self.config.agent_sync_required,
            }
        latest_row = conn.execute("SELECT MAX(seq) AS seq FROM language_events").fetchone()
        return {
            "owner_id": None,
            "latest_cursor": int(latest_row["seq"])
            if latest_row is not None and latest_row["seq"] is not None
            else 0,
            "event_count": int(
                conn.execute("SELECT COUNT(*) AS n FROM language_events").fetchone()["n"]
            ),
            "act_count": int(
                conn.execute("SELECT COUNT(*) AS n FROM language_acts").fetchone()["n"]
            ),
            "agent_count": int(
                conn.execute("SELECT COUNT(*) AS n FROM agent_cursors").fetchone()["n"]
            ),
            "max_lag": self.config.agent_max_lag,
            "sync_required": self.config.agent_sync_required,
        }

    def require_agent_sync(
        self,
        *,
        owner: Any,
        principal: Principal | None,
        client_id: Any = None,
    ) -> None:
        if not self.config.agent_sync_required:
            return
        if principal is None or principal.kind != "agent":
            return
        owner_id = _validate_owner(owner)
        if not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        client = self._language_client(principal, client_id)
        credential = self._language_credential(principal)
        conn = self.db.connection()
        latest = self._language_latest(conn, owner_id)
        row = conn.execute(
            "SELECT cursor_seq FROM agent_cursors WHERE credential_id = ? AND client_id = ?",
            (credential, client),
        ).fetchone()
        cursor = int(row["cursor_seq"]) if row is not None else 0
        if (row is None and latest > 0) or latest - cursor > self.config.agent_max_lag:
            raise LanguageSyncRequired(
                cursor=cursor,
                latest_cursor=latest,
                max_lag=self.config.agent_max_lag,
                client_id=client,
            )

    def _language_latest(self, conn: sqlite3.Connection, owner_id: str) -> int:
        row = conn.execute(
            "SELECT MAX(seq) AS seq FROM language_events WHERE owner_id = ?",
            (owner_id,),
        ).fetchone()
        return int(row["seq"]) if row is not None and row["seq"] is not None else 0

    def _language_floor(self, conn: sqlite3.Connection, owner_id: str) -> int:
        raw = conn.execute(
            "SELECT value FROM meta WHERE key = ?", (f"language_floor:{owner_id}",)
        ).fetchone()
        return int(raw["value"]) if raw is not None else 0

    def _language_credential(self, principal: Principal | None) -> str:
        if principal is not None and principal.credential_id:
            return principal.credential_id
        if principal is not None and principal.is_master:
            return "master"
        return "open"

    def _language_client(self, principal: Principal | None, client_id: Any) -> str:
        default = self._language_credential(principal)
        return _text_field(
            client_id, "client_id", default, max_chars=MAX_LANGUAGE_CLIENT
        ) or default

    def _check_owner_read(self, principal: Principal | None, owner_id: str) -> None:
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")

    def _language_event(self, row: sqlite3.Row) -> dict[str, Any]:
        try:
            payload = json.loads(str(row["payload"] or "{}"))
        except (TypeError, ValueError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        return {
            "seq": int(row["seq"]),
            "owner_id": str(row["owner_id"]),
            "lexicon_id": str(row["lexicon_id"]),
            "kind": str(row["kind"]),
            "term_id": int(row["term_id"]) if row["term_id"] is not None else None,
            "sense_id": int(row["sense_id"]) if row["sense_id"] is not None else None,
            "revision_id": int(row["revision_id"])
            if row["revision_id"] is not None
            else None,
            "actor_kind": str(row["actor_kind"]) if row["actor_kind"] is not None else None,
            "actor_model": str(row["actor_model"]) if row["actor_model"] is not None else None,
            "actor_credential_id": str(row["actor_credential_id"])
            if row["actor_credential_id"] is not None
            else None,
            "payload": payload,
            "created_at": int(row["created_at"]),
        }

    def _language_act_row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "owner_id": str(row["owner_id"]),
            "event_seq": int(row["event_seq"]),
            "from_lexicon_id": str(row["from_lexicon_id"]),
            "from_credential_id": str(row["from_credential_id"])
            if row["from_credential_id"] is not None
            else None,
            "from_kind": str(row["from_kind"]),
            "from_model": str(row["from_model"]) if row["from_model"] is not None else None,
            "to": {
                "owner": str(row["to_owner_id"]),
                "model": str(row["to_model"]) if row["to_model"] is not None else None,
                "client_id": str(row["to_client_id"])
                if row["to_client_id"] is not None
                else None,
            },
            "term_id": int(row["term_id"]),
            "sense_id": int(row["sense_id"]) if row["sense_id"] is not None else None,
            "act": str(row["kind"]),
            "text": str(row["text"]) if row["text"] is not None else None,
            "reply_to": str(row["reply_to"]) if row["reply_to"] is not None else None,
            "request_key": str(row["request_key"]) if row["request_key"] is not None else None,
            "created_at": int(row["created_at"]),
        }

    def _emit_language_event(
        self,
        conn: sqlite3.Connection,
        lexicon_id: str,
        kind: str,
        *,
        payload: dict[str, Any],
        now: int,
        term_id: int | None = None,
        sense_id: int | None = None,
        revision_id: int | None = None,
        actor_kind: str | None = None,
        actor_model: str | None = None,
        actor_credential_id: str | None = None,
    ) -> int:
        lexicon = conn.execute(
            "SELECT owner_id, kind, model FROM lexicons WHERE id = ?", (lexicon_id,)
        ).fetchone()
        if lexicon is None:
            raise ValidationError("The language event has no owning lexicon")
        cursor = conn.execute(
            "INSERT INTO language_events "
            "(owner_id, lexicon_id, kind, term_id, sense_id, revision_id, actor_kind, "
            "actor_model, actor_credential_id, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(lexicon["owner_id"]),
                lexicon_id,
                kind,
                term_id,
                sense_id,
                revision_id,
                actor_kind if actor_kind is not None else str(lexicon["kind"]),
                actor_model
                if actor_model is not None
                else (str(lexicon["model"]) if lexicon["model"] is not None else None),
                actor_credential_id,
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                now,
            ),
        )
        return _last_row_id(cursor)

    def _emit_sense_event(
        self,
        conn: sqlite3.Connection,
        sense_id: int,
        lexicon_id: str,
        kind: str,
        now: int,
    ) -> int:
        row = conn.execute(
            "SELECT s.term_id, s.definition, s.source, s.confidence, "
            "s.current_revision_id, s.model, t.norm, t.display "
            "FROM senses s JOIN terms t ON t.id = s.term_id WHERE s.id = ?",
            (sense_id,),
        ).fetchone()
        if row is None:
            return 0
        return self._emit_language_event(
            conn,
            lexicon_id,
            kind,
            term_id=int(row["term_id"]),
            sense_id=int(sense_id),
            revision_id=int(row["current_revision_id"])
            if row["current_revision_id"] is not None
            else None,
            payload={
                "term": str(row["display"]),
                "norm": str(row["norm"]),
                "term_id": int(row["term_id"]),
                "sense_id": int(sense_id),
                "revision_id": int(row["current_revision_id"])
                if row["current_revision_id"] is not None
                else None,
                "definition": str(row["definition"]),
                "source": str(row["source"]),
                "model": str(row["model"]) if row["model"] is not None else None,
                "confidence": float(row["confidence"]),
                "provisional": str(row["source"]) == "surface",
            },
            now=now,
        )

    def reindex(self) -> dict[str, Any]:
        """Re-embed every stored definition and observation in one transaction.

        Sense assignments and revision history stay put. Their vectors, context
        means, and occurrence similarities are rebuilt from the current rows.
        """
        if not self._embedding_reconfigure:
            raise ValidationError(
                "reindex needs a service opened for embedding reconfiguration"
            )
        spec = self.models.spec
        dim = spec.dim
        with self.db.transaction():
            conn = self.db.connection()
            senses = conn.execute(
                "SELECT id, definition FROM senses ORDER BY id"
            ).fetchall()
            revisions = conn.execute(
                "SELECT id, definition FROM sense_revisions ORDER BY id"
            ).fetchall()
            observations = conn.execute(
                "SELECT id, text FROM observations ORDER BY id"
            ).fetchall()

            for start in range(0, len(senses), 64):
                batch = senses[start:start + 64]
                vectors = self.models.embed(
                    [str(row["definition"]) for row in batch], kind="definition"
                )
                conn.executemany(
                    "UPDATE senses SET definition_vector = ?, dim = ? WHERE id = ?",
                    [(_pack(vector), dim, int(row["id"])) for row, vector in zip(batch, vectors)],
                )
            conn.execute("DELETE FROM sense_vector_log")
            conn.execute("INSERT INTO sense_vector_log (sense_id) SELECT id FROM senses")
            # Invalidate stored calibration baseline so it recomputes on the new embedding space.
            conn.execute("DELETE FROM meta WHERE key = 'calibration'")
            for start in range(0, len(revisions), 64):
                batch = revisions[start:start + 64]
                vectors = self.models.embed(
                    [str(row["definition"]) for row in batch], kind="definition"
                )
                conn.executemany(
                    "UPDATE sense_revisions SET definition_vector = ?, dim = ? WHERE id = ?",
                    [(_pack(vector), dim, int(row["id"])) for row, vector in zip(batch, vectors)],
                )
            for start in range(0, len(observations), 64):
                batch = observations[start:start + 64]
                vectors = self.models.embed(
                    [str(row["text"]) for row in batch], kind="context"
                )
                conn.executemany(
                    "UPDATE observations SET context_vector = ?, dim = ? WHERE id = ?",
                    [(_pack(vector), dim, int(row["id"])) for row, vector in zip(batch, vectors)],
                )

            # Rebuild the running, normalized context mean for each sense in the
            # order the observation rows were written.
            conn.execute("UPDATE senses SET context_vector = NULL, context_count = 0")
            grouped = conn.execute(
                "SELECT occ.sense_id AS sense_id, o.id AS observation_id, "
                "o.context_vector AS vector, SUM(occ.count) AS weight "
                "FROM occurrences occ JOIN observations o ON o.id = occ.observation_id "
                "WHERE occ.sense_id IS NOT NULL "
                "GROUP BY occ.sense_id, o.id ORDER BY occ.sense_id, o.id"
            ).fetchall()
            contexts: dict[int, tuple[np.ndarray, int]] = {}
            for row in grouped:
                sense_id = int(row["sense_id"])
                vector = np.frombuffer(row["vector"], dtype=np.float32) if row["vector"] else None
                if vector is None or vector.size != dim:
                    continue
                weight = int(row["weight"])
                previous, merged = contexts.get(sense_id, (None, 0))
                current = np.asarray(vector, dtype=np.float32)
                if previous is not None and merged > 0:
                    combined = current * weight + previous * merged
                    norm = float(np.linalg.norm(combined))
                    if norm > 0:
                        combined = combined / norm
                    current = combined
                contexts[sense_id] = (current, merged + weight)
            for sense_id, (vector, count) in contexts.items():
                conn.execute(
                    "UPDATE senses SET context_vector = ?, context_count = ? WHERE id = ?",
                    (_pack(vector), count, sense_id),
                )

            # Similarity is descriptive provenance, not the assignment itself.
            rows = conn.execute(
                "SELECT occ.id AS occurrence_id, o.context_vector AS context, "
                "s.definition_vector AS definition, o.dim AS context_dim, s.dim AS sense_dim "
                "FROM occurrences occ "
                "JOIN observations o ON o.id = occ.observation_id "
                "JOIN senses s ON s.id = occ.sense_id "
                "WHERE occ.sense_id IS NOT NULL"
            ).fetchall()
            for row in rows:
                if int(row["context_dim"] or 0) != dim or int(row["sense_dim"] or 0) != dim:
                    continue
                similarity = _cosine(
                    np.frombuffer(row["context"], dtype=np.float32),
                    np.frombuffer(row["definition"], dtype=np.float32),
                )
                conn.execute(
                    "UPDATE occurrences SET similarity = ? WHERE id = ?",
                    (float(similarity), int(row["occurrence_id"])),
                )

            self.db.meta_set("embed_provider", spec.provider)
            self.db.meta_set("embed_model", spec.model)
            self.db.meta_set("embed_dim", str(spec.dim))
            conn.execute("DELETE FROM embedding_cache")
            self.db.bump_epoch()
        self.clear_caches()
        self._compute_calibration()
        return {
            "provider": spec.provider,
            "model": spec.model,
            "dim": spec.dim,
            "senses": len(senses),
            "revisions": len(revisions),
            "observations": len(observations),
            "reembedded": len(senses) + len(revisions) + len(observations),
            "contexts": len(contexts),
        }

    def clear_caches(self) -> None:
        with self._clarify_lock:
            self._clarify_cache.clear()
        with self._phrase_lock:
            self._phrase_cache.clear()
        self.models.clear_memory_cache()

    # -- credentials ------------------------------------------------------------

    def create_credential(
        self,
        owner: Any,
        *,
        kind: str = "agent",
        model: Any = None,
        label: str = "",
        principal: Principal | None = None,
    ) -> dict[str, Any]:
        if principal is not None and not principal.is_master:
            raise ForbiddenError("Only the master credential may create credentials")
        owner_id = _validate_owner(owner)
        kind = str(kind or "agent").lower()
        if kind not in {"human", "agent"}:
            raise ValidationError("credential kind must be human or agent")
        if kind == "agent":
            if model in (None, ""):
                raise ValidationError("an agent credential needs a model")
            model_value = _validate_model(model)
        else:
            model_value = None
        if kind == "human" and model is not None:
            raise ValidationError("a human credential must not name a model")
        label_value = _validate_label(label, "credential label") if label else (model_value or owner_id)
        token = f"atl_{'a' if kind == 'agent' else 'h'}_{secrets.token_urlsafe(32)}"
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        credential_id = f"cred_{secrets.token_hex(8)}"
        with self.db.transaction():
            conn = self.db.connection()
            self._ensure_owner(conn, owner_id, None)
            conn.execute(
                "INSERT INTO credentials "
                "(id, owner_id, kind, model, label, token_hash, token_prefix, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    credential_id,
                    owner_id,
                    kind,
                    model_value,
                    label_value,
                    digest,
                    token[:12],
                    self._clock(),
                ),
            )
        return {
            "id": credential_id,
            "owner_id": owner_id,
            "kind": kind,
            "model": model_value,
            "label": label_value,
            "token": token,
            "token_prefix": token[:12],
            "note": "The token is shown once. Store it now; only its hash remains.",
        }

    def list_credentials(self, owner: Any) -> list[dict[str, Any]]:
        owner_id = _validate_owner(owner)
        rows = self.db.connection().execute(
            "SELECT id, owner_id, kind, model, label, token_prefix, created_at, "
            "last_used_at, revoked_at FROM credentials WHERE owner_id = ? "
            "ORDER BY created_at DESC",
            (owner_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def revoke_credential(self, credential_id: str) -> None:
        if not isinstance(credential_id, str) or not credential_id:
            raise ValidationError("credential id is required")
        with self.db.transaction():
            cursor = self.db.connection().execute(
                "UPDATE credentials SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (self._clock(), credential_id),
            )
            if cursor.rowcount == 0:
                existing = self.db.connection().execute(
                    "SELECT 1 FROM credentials WHERE id = ?", (credential_id,)
                ).fetchone()
                if existing is None:
                    raise NotFoundError("Credential not found")
                raise ConflictError("Credential was already revoked")

    def authenticate(self, token: str | None, *, touch: bool = True) -> Principal | None:
        if not token:
            return None
        # Compare bytes so a non-ASCII header cannot raise inside compare_digest.
        if self.config.token and secrets.compare_digest(
            token.encode("utf-8"), self.config.token.encode("utf-8")
        ):
            return Principal("master", None, None, None)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        row = self.db.connection().execute(
            "SELECT id, owner_id, kind, model FROM credentials "
            "WHERE token_hash = ? AND revoked_at IS NULL",
            (digest,),
        ).fetchone()
        if row is None:
            return None
        credential_id = str(row["id"])
        now = self._clock()
        with self._credential_seen_lock:
            previous = self._credential_seen.get(credential_id)
            should_touch = touch and (previous is None or now - previous > 60_000)
            if should_touch:
                self._credential_seen[credential_id] = now
        if should_touch:
            # Best-effort touch: avoid failing authenticated reads under write contention.
            try:
                with self.db.transaction():
                    self.db.connection().execute(
                        "UPDATE credentials SET last_used_at = ? WHERE id = ?",
                        (now, credential_id),
                    )
            except (StorageBusy, sqlite3.Error):
                pass
        return Principal(
            str(row["kind"]),
            str(row["owner_id"]),
            str(row["model"]) if row["model"] is not None else None,
            str(row["id"]),
        )

    # -- ingestion --------------------------------------------------------------

    def _ingest_preflight(
        self,
        *,
        owner: Any,
        text: Any,
        author_kind: str,
        author_name: Any,
        model: Any,
        role: str,
        source: str,
        conversation_id: Any,
        observed_at: Any,
        definitions: Any,
        metadata: Any,
        principal: Principal | None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        kind = str(author_kind or "human").lower()
        if kind not in {"human", "agent"}:
            raise ValidationError("author_kind must be human or agent")
        if principal is not None:
            if not principal.is_master and principal.owner_id != owner_id:
                raise ForbiddenError("This credential belongs to another owner")
            if principal.kind == "agent":
                if kind != "agent":
                    raise ForbiddenError("An agent credential cannot write the human lane")
                if principal.model is not None and model and str(model) != principal.model:
                    raise ForbiddenError("An agent credential cannot write another model's lane")
                model = principal.model
            elif principal.kind == "human" and kind != "human":
                raise ForbiddenError("A human credential cannot write an agent lane")
        if kind == "agent":
            model_value = _validate_model(model)
            lexicon_id = self._lexicon_id(owner_id, "agent", model_value)
            default_source = "agent"
        else:
            if model not in (None, ""):
                raise ValidationError("model is only valid for an agent author")
            model_value = None
            lexicon_id = self._lexicon_id(owner_id, "human", None)
            default_source = "manual"
        try:
            text_value = validate_observation_text(text, self.config.max_text_chars)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        source_value = _code_field(source, "source", "chat", OBSERVATION_SOURCES)
        _check_observation_source(principal, source_value)
        role_value = _code_field(role, "role", "user")
        conversation_value = _text_field(
            conversation_id, "conversation_id", "", max_chars=128
        ) or None
        observed_at_value = parse_timestamp(observed_at)
        author_value = _text_field(
            author_name,
            "author_name",
            author_kind == "agent" and (model_value or "agent") or "human",
            max_chars=80,
        )
        metadata_value = _metadata(metadata)
        prepared = self._prepare_definitions(
            definitions, default_source, model_value, principal
        )
        return {
            "owner_id": owner_id,
            "kind": kind,
            "model_value": model_value,
            "lexicon_id": lexicon_id,
            "text_value": text_value,
            "source_value": source_value,
            "role_value": role_value,
            "conversation_value": conversation_value,
            "observed_at_value": observed_at_value,
            "author_value": author_value,
            "metadata_value": metadata_value,
            "prepared": prepared,
        }

    def enqueue_ingest(
        self,
        *,
        owner: Any,
        text: Any,
        author_kind: str = "human",
        author_name: str = "",
        model: Any = None,
        role: str = "user",
        source: str = "chat",
        conversation_id: Any = None,
        observed_at: Any = None,
        definitions: Any = None,
        extract: bool = False,
        provisional_terms: bool | None = None,
        metadata: Any = None,
        request_key: Any = None,
        principal: Principal | None = None,
    ) -> dict[str, Any]:
        inputs = self._ingest_preflight(
            owner=owner,
            text=text,
            author_kind=author_kind,
            author_name=author_name,
            model=model,
            role=role,
            source=source,
            conversation_id=conversation_id,
            observed_at=observed_at,
            definitions=definitions,
            metadata=metadata,
            principal=principal,
        )
        request_value = _text_field(request_key, "request_key", "", max_chars=128) or None
        payload = {
            "owner": inputs["owner_id"],
            "text": inputs["text_value"],
            "author_kind": inputs["kind"],
            "author_name": inputs["author_value"],
            "model": inputs["model_value"],
            "role": inputs["role_value"],
            "source": inputs["source_value"],
            "conversation_id": inputs["conversation_value"],
            "observed_at": inputs["observed_at_value"],
            "definitions": [
                {
                    "term": item.term_display,
                    "definition": item.definition,
                    "source": item.source,
                    "model": item.model,
                    "confidence": item.confidence,
                    "note": item.note,
                }
                for item in inputs["prepared"]
            ],
            "extract": bool(extract),
            "provisional_terms": provisional_terms,
            "metadata": inputs["metadata_value"],
            "principal": (
                {
                    "kind": principal.kind,
                    "owner_id": principal.owner_id,
                    "model": principal.model,
                    "credential_id": principal.credential_id,
                }
                if principal is not None
                else None
            ),
        }
        inbox_id = f"inb_{secrets.token_hex(8)}"
        now = self._clock()
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        identity_payload = dict(payload)
        identity_payload["observed_at"] = (
            inputs["observed_at_value"] if observed_at is not None else None
        )
        request_hash = hashlib.sha256(
            json.dumps(
                identity_payload, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        if request_value is not None:
            existing = self.db.connection().execute(
                "SELECT id, owner_id, lexicon_id, status, request_hash FROM inbox "
                "WHERE owner_id = ? AND request_key = ?",
                (inputs["owner_id"], request_value),
            ).fetchone()
            if existing is not None:
                if str(existing["request_hash"] or "") != request_hash:
                    raise ConflictError(
                        "This request_key was already used with a different payload"
                    )
                return {
                    "id": str(existing["id"]),
                    "status": str(existing["status"]),
                    "owner_id": str(existing["owner_id"]),
                    "lexicon_id": str(existing["lexicon_id"]),
                    "deduplicated": True,
                }
        try:
            with self.db.transaction():
                self.db.connection().execute(
                    "INSERT INTO inbox "
                    "(id, owner_id, lexicon_id, request_key, request_hash, payload, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        inbox_id,
                        inputs["owner_id"],
                        inputs["lexicon_id"],
                        request_value,
                        request_hash,
                        serialized,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            with self.db.transaction():
                existing = self.db.connection().execute(
                    "SELECT id, owner_id, lexicon_id, status, request_hash FROM inbox "
                    "WHERE owner_id = ? AND request_key = ?",
                    (inputs["owner_id"], request_value),
                ).fetchone()
            if existing is None:
                raise ConflictError("Concurrent inbox write conflict; please retry") from exc
            if str(existing["request_hash"] or "") != request_hash:
                raise ConflictError(
                    "This request_key was already used with a different payload"
                )
            return {
                "id": str(existing["id"]),
                "status": str(existing["status"]),
                "owner_id": str(existing["owner_id"]),
                "lexicon_id": str(existing["lexicon_id"]),
                "deduplicated": True,
            }
        return {
            "id": inbox_id,
            "status": "pending",
            "owner_id": inputs["owner_id"],
            "lexicon_id": inputs["lexicon_id"],
            "deduplicated": False,
        }

    @contextmanager
    def _write_transaction(self):
        conn = self.db.connection()
        if self.db.in_transaction():
            yield conn
            return
        with self.db.transaction() as conn:
            yield conn

    def ingest(
        self,
        *,
        owner: Any,
        text: Any,
        author_kind: str = "human",
        author_name: str = "",
        model: Any = None,
        role: str = "user",
        source: str = "chat",
        conversation_id: Any = None,
        observed_at: Any = None,
        definitions: Any = None,
        extract: bool = False,
        provisional_terms: bool | None = None,
        metadata: Any = None,
        inbox_id: Any = None,
        principal: Principal | None = None,
        lease_token: str | None = None,
    ) -> dict[str, Any]:
        inputs = self._ingest_preflight(
            owner=owner,
            text=text,
            author_kind=author_kind,
            author_name=author_name,
            model=model,
            role=role,
            source=source,
            conversation_id=conversation_id,
            observed_at=observed_at,
            definitions=definitions,
            metadata=metadata,
            principal=principal,
        )
        owner_id = inputs["owner_id"]
        kind = inputs["kind"]
        model_value = inputs["model_value"]
        lexicon_id = inputs["lexicon_id"]
        text_value = inputs["text_value"]
        source_value = inputs["source_value"]
        role_value = inputs["role_value"]
        conversation_value = inputs["conversation_value"]
        observed_at_value = inputs["observed_at_value"]
        author_value = inputs["author_value"]
        metadata_value = inputs["metadata_value"]
        prepared = inputs["prepared"]
        inbox_value = _text_field(inbox_id, "inbox_id", "", max_chars=64) or None
        if lease_token is not None and inbox_value is None:
            raise ValidationError("lease_token requires an inbox_id")
        if inbox_value is not None:
            existing = self.db.connection().execute(
                "SELECT id, owner_id, lexicon_id, timestamp_token FROM observations "
                "WHERE inbox_id = ?",
                (inbox_value,),
            ).fetchone()
            if existing is not None:
                if lease_token is not None:
                    with self._write_transaction():
                        conn = self.db.connection()
                        self._require_inbox_lease(conn, inbox_value, lease_token)
                        self._finish_inbox(conn, inbox_value, lease_token, self._clock())
                return {
                    "observation_id": int(existing["id"]),
                    "owner_id": str(existing["owner_id"]),
                    "lexicon_id": str(existing["lexicon_id"]),
                    "timestamp_token": str(existing["timestamp_token"]),
                    "terms": [],
                    "definitions": 0,
                    "changed_senses": 0,
                    "warnings": ["This inbox item was already processed."],
                    "degraded": False,
                    "duplicate": True,
                }
        now = self._clock()
        warnings: list[str] = []
        degraded = False
        raw_tokens = content_tokens(text_value)
        occurrence_items = self._occurrence_items(text_value, raw_tokens)
        self._add_existing_phrase_occurrences(
            self.db.connection(), lexicon_id, text_value, occurrence_items, raw_tokens
        )
        if len(occurrence_items) > MAX_OCCURRENCE_TERMS:
            raise ValidationError(
                f"One observation may introduce at most {MAX_OCCURRENCE_TERMS} distinct terms"
            )
        explicit_norms = {item.term_norm for item in prepared}
        if extract:
            if not self.models.has_chat:
                warnings.append(
                    "No local chat model is configured; no new definitions were inferred."
                )
                degraded = True
            else:
                if len(text_value) > EXTRACTION_TEXT_LIMIT:
                    warnings.append(
                        f"Definition extraction examined the first {EXTRACTION_TEXT_LIMIT} "
                        f"of {len(text_value)} characters; the full text is stored."
                    )
                    degraded = True
                context_rows = self._definition_context(
                    self.db.connection(), lexicon_id, occurrence_items.keys()
                )
                try:
                    inferred = self._extract_definitions(
                        text_value, occurrence_items, context_rows
                    )
                except (ProviderUnavailable, ModelOutputError):
                    warnings.append(
                        "Local definition extraction did not complete; "
                        "the observation is stored without inferred definitions."
                    )
                    degraded = True
                else:
                    for definition in inferred:
                        if definition.term_norm not in explicit_norms:
                            prepared.append(definition)
                if len(prepared) > MAX_DEFINITIONS:
                    dropped = len(prepared) - MAX_DEFINITIONS
                    prepared = prepared[:MAX_DEFINITIONS]
                    warnings.append(
                        f"Truncated {dropped} inferred definition(s) to stay within the "
                        f"{MAX_DEFINITIONS}-definition limit."
                    )
                    degraded = True
        for definition in prepared:
            if definition.term_norm not in occurrence_items:
                phrase = self._phrase_occurrence(text_value, definition.term_norm)
                if phrase is not None:
                    occurrence_items[definition.term_norm] = phrase
        existing = self._existing_terms(
            self.db.connection(),
            lexicon_id,
            set(occurrence_items) | {item.term_norm for item in prepared},
        )
        definition_norms = {item.term_norm for item in prepared}
        provisional: list[tuple[_Occurrence, str]] = []
        for norm, occurrence in occurrence_items.items():
            if norm in definition_norms:
                continue
            info = existing.get(norm)
            if info is None or int(info["sense_count"]) == 0:
                provisional.append((occurrence, occurrence.display))
        keep_provisional = provisional_terms
        if keep_provisional is None:
            # The person's own vocabulary keeps surface terms by default; an
            # agent lane grows from definitions, not from every word the model
            # happened to use. Callers can override either way.
            keep_provisional = inputs["kind"] == "human"
        if not keep_provisional:
            provisional_norms = {occurrence.norm for occurrence, _ in provisional}
            occurrence_items = {
                norm: occurrence
                for norm, occurrence in occurrence_items.items()
                if norm not in provisional_norms
            }
            provisional = []
        context_vector = self.models.embed([text_value], kind="context")[0]
        definition_vectors = (
            self.models.embed([item.definition for item in prepared], kind="definition")
            if prepared
            else []
        )
        provisional_vectors = (
            self.models.embed([entry[1] for entry in provisional], kind="surface")
            if provisional
            else []
        )
        stored_metadata = dict(metadata_value)
        stored_metadata["atwintology"] = {
            "warnings": warnings,
            "degraded": degraded,
            "extracted": bool(extract),
        }
        if len(json.dumps(stored_metadata, ensure_ascii=False)) > 6_000:
            raise ValidationError("metadata is too large once provenance is included")
        with self._write_transaction():
            conn = self.db.connection()
            if lease_token is not None:
                self._require_inbox_lease(conn, str(inbox_value), lease_token)
            _ensure_credential_active(conn, principal)
            self._ensure_owner(conn, owner_id, None)
            if kind == "human":
                self._ensure_lexicon(conn, owner_id, "human", None)
            else:
                self._ensure_lexicon(conn, owner_id, "agent", model_value)
            try:
                observation_id = self._insert_observation(
                    conn,
                    owner_id=owner_id,
                    lexicon_id=lexicon_id,
                    author_kind=kind,
                    author_name=author_value,
                    model=model_value,
                    role=role_value,
                    text=text_value,
                    source=source_value,
                    conversation_id=conversation_value,
                    observed_at=observed_at_value,
                    created_at=now,
                    context_vector=context_vector,
                    metadata=stored_metadata,
                    inbox_id=inbox_value,
                )
            except sqlite3.IntegrityError:
                if inbox_value is not None:
                    existing = conn.execute(
                        "SELECT id, owner_id, lexicon_id, timestamp_token FROM observations "
                        "WHERE inbox_id = ?",
                        (inbox_value,),
                    ).fetchone()
                    if existing is not None:
                        if lease_token is not None:
                            self._finish_inbox(
                                conn, str(inbox_value), lease_token, now
                            )
                        return {
                            "observation_id": int(existing["id"]),
                            "owner_id": str(existing["owner_id"]),
                            "lexicon_id": str(existing["lexicon_id"]),
                            "timestamp_token": str(existing["timestamp_token"]),
                            "terms": [],
                            "definitions": 0,
                            "changed_senses": 0,
                            "warnings": ["This inbox item was already processed."],
                            "degraded": False,
                            "duplicate": True,
                        }
                raise
            term_ids: dict[str, int] = {}
            for norm, occurrence in occurrence_items.items():
                term_id = self._ensure_term(
                    conn, lexicon_id, norm, occurrence.display, now
                )
                term_ids[norm] = term_id
                self._upsert_surfaces(
                    conn, term_id, occurrence.surface_counts, observed_at_value
                )
            for definition in prepared:
                if definition.term_norm not in term_ids:
                    term_id = self._ensure_term(
                        conn, lexicon_id, definition.term_norm, definition.term_display, now
                    )
                    term_ids[definition.term_norm] = term_id
            changed_senses: set[int] = set()
            for definition, vector in zip(prepared, definition_vectors):
                term_id = term_ids[definition.term_norm]
                if definition.term_norm in term_ids:
                    self._guard_term_contention(
                        conn,
                        owner_id,
                        definition.term_norm,
                        actor_kind=kind,
                        actor_model=model_value,
                        principal=principal,
                        now=now,
                    )
                before_changed = set(changed_senses)
                self._apply_definition(
                    conn,
                    term_id=term_id,
                    lexicon_id=lexicon_id,
                    definition=definition,
                    vector=vector,
                    observation_id=observation_id,
                    observed_at=observed_at_value,
                    now=now,
                    changed=changed_senses,
                )
                if changed_senses != before_changed:
                    self._record_term_contention(
                        conn,
                        owner_id,
                        definition.term_norm,
                        actor_kind=kind,
                        actor_model=model_value,
                        principal=principal,
                        now=now,
                    )
            for (occurrence, _), vector in zip(provisional, provisional_vectors):
                provisional_term_id = term_ids.get(occurrence.norm)
                if provisional_term_id is None:
                    continue
                if self._sense_count(conn, provisional_term_id) > 0:
                    continue
                self._insert_sense(
                    conn,
                    term_id=provisional_term_id,
                    definition="",
                    vector=vector,
                    source="surface",
                    model=None,
                    confidence=0.15,
                    observation_id=None,
                    observed_at=observed_at_value,
                    now=now,
                    lexicon_id=lexicon_id,
                )
            for occurrence in occurrence_items.values():
                occurrence_term_id = term_ids.get(occurrence.norm)
                if occurrence_term_id is None:
                    continue
                sense_id, similarity, assigned_by = self._choose_sense(
                    conn, occurrence_term_id, context_vector
                )
                self._insert_occurrence(
                    conn,
                    observation_id=observation_id,
                    term_id=occurrence_term_id,
                    sense_id=sense_id,
                    item=occurrence,
                    observed_at=observed_at_value,
                    similarity=similarity,
                    assigned_by=assigned_by,
                )
                self._record_usage(
                    conn,
                    term_id=occurrence_term_id,
                    sense_id=sense_id,
                    item=occurrence,
                    observed_at=observed_at_value,
                    context_vector=context_vector,
                    now=now,
                    lexicon_id=lexicon_id,
                )
            if changed_senses:
                self._create_clarifications(
                    conn, lexicon_id, changed_senses, now, warnings
                )
            if warnings:
                stored_metadata["atwintology"]["warnings"] = list(warnings)
                conn.execute(
                    "UPDATE observations SET metadata = ? WHERE id = ?",
                    (json.dumps(stored_metadata, ensure_ascii=False), observation_id),
                )
            conn.execute(
                "UPDATE lexicons SET updated_at = ? WHERE id = ?", (now, lexicon_id)
            )
            if lease_token is not None:
                self._finish_inbox(conn, str(inbox_value), lease_token, now)
            self.db.bump_epoch()
        return {
            "observation_id": observation_id,
            "owner_id": owner_id,
            "lexicon_id": lexicon_id,
            "timestamp_token": minute_token(observed_at_value),
            "terms": sorted(term_ids),
            "definitions": len(prepared),
            "changed_senses": len(changed_senses),
            "warnings": warnings,
            "degraded": degraded,
            "duplicate": False,
        }

    def _require_inbox_lease(
        self, conn: sqlite3.Connection, inbox_id: str, lease_token: str
    ) -> None:
        row = conn.execute(
            "SELECT status, lease_token FROM inbox WHERE id = ?",
            (inbox_id,),
        ).fetchone()
        if (
            row is None
            or str(row["status"]) != "processing"
            or str(row["lease_token"] or "") != lease_token
        ):
            raise LeaseLost("The worker lease was lost before the lexicon write")

    def _finish_inbox(
        self,
        conn: sqlite3.Connection,
        inbox_id: str,
        lease_token: str,
        now: int,
    ) -> None:
        cursor = conn.execute(
            "UPDATE inbox SET status = 'done', finished_at = ?, lease_token = NULL, "
            "error = NULL WHERE id = ? AND status = 'processing' AND lease_token = ?",
            (now, inbox_id, lease_token),
        )
        if cursor.rowcount != 1:
            raise LeaseLost("The worker lease was lost before the inbox was finished")

    def _prepare_definitions(
        self,
        definitions: Any,
        default_source: str,
        model: str | None,
        principal: "Principal | None" = None,
    ) -> list[_Definition]:
        if definitions is None:
            return []
        if not isinstance(definitions, list):
            raise ValidationError("definitions must be a list")
        if len(definitions) > MAX_DEFINITIONS:
            raise ValidationError(f"At most {MAX_DEFINITIONS} definitions are accepted at once")
        prepared: list[_Definition] = []
        for raw in definitions:
            if not isinstance(raw, dict):
                raise ValidationError("each definition must be an object")
            raw_term = raw.get("term")
            if not isinstance(raw_term, str):
                raise ValidationError("each definition needs a term")
            try:
                norm = normalize_term(raw_term)
            except ValueError as exc:
                raise ValidationError(f"invalid term: {exc}") from exc
            definition = _clean_definition(raw.get("definition"))
            source_value = str(raw.get("source") or default_source).strip().lower()
            if source_value not in EXTERNAL_DEFINITION_SOURCES:
                raise ValidationError("definition source must be manual, agent, or import")
            _check_definition_source(principal, source_value)
            confidence_value = _confidence(
                raw.get("confidence"), 0.9 if source_value == "manual" else 0.8
            )
            note = raw.get("note")
            note_value = _clean_note(note) if note is not None else None
            prepared.append(
                _Definition(
                    term=normalize_surface(raw_term),
                    term_norm=norm,
                    term_display=normalize_surface(raw_term),
                    definition=definition,
                    confidence=confidence_value,
                    source=source_value,
                    model=model if source_value == "agent" else None,
                    note=note_value,
                )
            )
        return prepared

    def _extract_definitions(
        self,
        text: str,
        occurrence_items: dict[str, _Occurrence],
        context_rows: list[dict[str, Any]],
    ) -> list[_Definition]:
        prompt = _extraction_prompt(
            text[:EXTRACTION_TEXT_LIMIT], context_rows, self.models.chat_model or "local"
        )
        payload = self.models.generate_json(
            _EXTRACTION_SYSTEM,
            prompt,
            max_tokens=900,
        )
        if isinstance(payload, dict):
            if isinstance(payload.get("terms"), list):
                raw_terms = payload["terms"]
            elif "term" in payload:
                raw_terms = [payload]
            else:
                raise ModelOutputError("The local model did not return a terms list")
        elif isinstance(payload, list):
            raw_terms = payload
        else:
            raise ModelOutputError("The local model returned an unexpected shape")
        found: list[_Definition] = []
        seen: set[str] = set()
        for raw in raw_terms[:12]:
            if not isinstance(raw, dict):
                continue
            raw_term = raw.get("term")
            if not isinstance(raw_term, str):
                continue
            try:
                norm = normalize_term(raw_term)
            except ValueError:
                continue
            if norm in seen:
                continue
            if _phrase_pattern(norm).search(text) is None:
                continue
            if " " not in norm and norm in STOPWORDS:
                continue
            if norm in occurrence_items:
                display = occurrence_items[norm].display
            else:
                match = _phrase_pattern(norm).search(text)
                display = match.group(0) if match else normalize_surface(raw_term)
            try:
                definition = _clean_definition(raw.get("definition"))
            except ValidationError:
                continue
            try:
                confidence_value = _confidence(raw.get("confidence"), 0.55)
            except ValidationError:
                confidence_value = 0.55
            found.append(
                _Definition(
                    term=normalize_surface(raw_term),
                    term_norm=norm,
                    term_display=display,
                    definition=definition,
                    confidence=confidence_value,
                    source="llm",
                    model=self.models.chat_model,
                )
            )
            seen.add(norm)
            if len(found) >= 8:
                break
        return found

    def _definition_context(
        self,
        conn: sqlite3.Connection,
        lexicon_id: str,
        norms: Iterable[str],
    ) -> list[dict[str, Any]]:
        values = list(dict.fromkeys(norms))
        rows: list[dict[str, Any]] = []
        for chunk in _chunks(values):
            placeholders = ",".join("?" for _ in chunk)
            found = conn.execute(
                "SELECT t.norm, t.display, s.definition, s.source, s.usage_count "
                "FROM terms t JOIN senses s ON s.term_id = t.id "
                "WHERE t.lexicon_id = ? AND t.norm IN (" + placeholders + ") "
                "AND s.source != 'surface' "
                "ORDER BY s.usage_count DESC, s.id",
                (lexicon_id, *chunk),
            ).fetchall()
            rows.extend(dict(row) for row in found)
        grouped: dict[str, dict[str, Any]] = {}
        for row in rows:
            entry = grouped.setdefault(
                str(row["norm"]),
                {"term": str(row["display"]), "definitions": []},
            )
            if len(entry["definitions"]) < 2 and row["definition"]:
                entry["definitions"].append(str(row["definition"]))
        return list(grouped.values())[:12]

    def _occurrence_items(self, text: str, tokens: Sequence[Any]) -> dict[str, _Occurrence]:
        items: dict[str, _Occurrence] = {}
        first_spans: dict[str, tuple[int, int]] = {}
        for token in tokens:
            entry = items.get(token.norm)
            if entry is None:
                entry = _Occurrence(
                    norm=token.norm,
                    display=token.surface,
                    count=0,
                    context="",
                    surface_counts={},
                )
                items[token.norm] = entry
                first_spans[token.norm] = (token.start, token.end)
            entry.count += 1
            entry.surface_counts[token.surface] = entry.surface_counts.get(token.surface, 0) + 1
            if entry.surface_counts[token.surface] > entry.surface_counts.get(entry.display, 0):
                entry.display = token.surface
        for norm, (start, end) in first_spans.items():
            items[norm].context = sentence_context(text, start, end)
        return items

    def _add_existing_phrase_occurrences(
        self,
        conn: sqlite3.Connection,
        lexicon_id: str,
        text: str,
        occurrence_items: dict[str, _Occurrence],
        raw_tokens: Sequence[Any],
    ) -> None:
        max_id = int(
            conn.execute(
                "SELECT COALESCE(MAX(id), 0) FROM terms WHERE lexicon_id = ?",
                (lexicon_id,),
            ).fetchone()[0]
        )
        with self._phrase_lock:
            cached = self._phrase_cache.get(lexicon_id)
        by_first: dict[str, list[str]]
        if cached is not None and cached[0] == max_id:
            by_first = cached[1]
        else:
            rows = conn.execute(
                "SELECT norm FROM terms WHERE lexicon_id = ? AND instr(norm, ' ') > 0",
                (lexicon_id,),
            ).fetchall()
            by_first = {}
            for row in rows:
                norm = str(row["norm"])
                by_first.setdefault(norm.split(" ", 1)[0], []).append(norm)
            with self._phrase_lock:
                self._phrase_cache[lexicon_id] = (max_id, by_first)
        token_norms = {str(token.norm) for token in raw_tokens}
        for first in token_norms:
            for norm in by_first.get(first, ()):
                if norm in occurrence_items:
                    continue
                occurrence = self._phrase_occurrence(text, norm)
                if occurrence is not None:
                    occurrence_items[norm] = occurrence

    def _phrase_occurrence(self, text: str, norm: str) -> _Occurrence | None:
        matches = list(_phrase_pattern(norm).finditer(text))
        if not matches:
            return None
        first = matches[0]
        return _Occurrence(
            norm=norm,
            display=first.group(0),
            count=len(matches),
            context=sentence_context(text, first.start(), first.end()),
            surface_counts={first.group(0): len(matches)},
        )

    def _existing_terms(
        self, conn: sqlite3.Connection, lexicon_id: str, norms: Iterable[str]
    ) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        values = list(dict.fromkeys(norms))
        for chunk in _chunks(values):
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT t.id, t.norm, t.display, COUNT(s.id) AS sense_count, "
                "COALESCE(SUM(CASE WHEN s.source = 'surface' THEN 1 ELSE 0 END), 0) "
                "AS provisional_count "
                "FROM terms t LEFT JOIN senses s ON s.term_id = t.id "
                "WHERE t.lexicon_id = ? AND t.norm IN (" + placeholders + ") "
                "GROUP BY t.id",
                (lexicon_id, *chunk),
            ).fetchall()
            for row in rows:
                result[str(row["norm"])] = dict(row)
        return result

    def _insert_observation(
        self,
        conn: sqlite3.Connection,
        *,
        owner_id: str,
        lexicon_id: str,
        author_kind: str,
        author_name: str,
        model: str | None,
        role: str,
        text: str,
        source: str,
        conversation_id: str | None,
        observed_at: int,
        created_at: int,
        context_vector: Sequence[float],
        metadata: dict[str, Any],
        inbox_id: str | None = None,
    ) -> int:
        cursor = conn.execute(
            "INSERT INTO observations "
            "(owner_id, lexicon_id, author_kind, author_name, model, role, text, source, "
            " conversation_id, observed_at, created_at, timestamp_token, inbox_id, "
            " context_vector, dim, metadata) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                owner_id,
                lexicon_id,
                author_kind,
                author_name,
                model,
                role,
                text,
                source,
                conversation_id,
                observed_at,
                created_at,
                minute_token(observed_at),
                inbox_id,
                _pack(context_vector),
                len(context_vector),
                json.dumps(metadata, ensure_ascii=False),
            ),
        )
        return _last_row_id(cursor)

    def _ensure_term(
        self, conn: sqlite3.Connection, lexicon_id: str, norm: str, display: str, now: int
    ) -> int:
        row = conn.execute(
            "SELECT id FROM terms WHERE lexicon_id = ? AND norm = ?", (lexicon_id, norm)
        ).fetchone()
        if row is not None:
            return int(row["id"])
        cursor = conn.execute(
            "INSERT INTO terms (lexicon_id, norm, display, stem, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (lexicon_id, norm, display, _stem(display), now, now),
        )
        return _last_row_id(cursor)

    def _upsert_surfaces(
        self, conn: sqlite3.Connection, term_id: int, surfaces: dict[str, int], first_seen: int
    ) -> None:
        for surface, count in surfaces.items():
            if not count:
                continue
            conn.execute(
                "INSERT INTO term_surfaces (term_id, surface, count, first_seen) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(term_id, surface) DO UPDATE SET count = count + excluded.count",
                (term_id, surface, count, first_seen),
            )

    def _sense_count(self, conn: sqlite3.Connection, term_id: int) -> int:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM senses WHERE term_id = ?", (term_id,)
        ).fetchone()
        return int(row["n"])

    def _apply_definition(
        self,
        conn: sqlite3.Connection,
        *,
        term_id: int,
        lexicon_id: str,
        definition: _Definition,
        vector: Sequence[float],
        observation_id: int | None,
        observed_at: int,
        now: int,
        changed: set[int],
        mode: str = "auto",
        sense_id: int | None = None,
    ) -> int:
        if mode not in {"auto", "update", "new"}:
            raise ValidationError("definition mode must be auto, update, or new")
        rows = conn.execute(
            "SELECT id, definition, definition_vector, source, model, confidence, "
            "current_revision_id FROM senses "
            "WHERE term_id = ? ORDER BY usage_count DESC, id",
            (term_id,),
        ).fetchall()
        vector_array = np.asarray(vector, dtype=np.float32)
        row = None
        if mode == "new":
            row = None
        elif mode == "update":
            if sense_id is not None:
                row = next((item for item in rows if int(item["id"]) == int(sense_id)), None)
                if row is None:
                    raise NotFoundError("That sense does not belong to this term")
            elif rows:
                row = rows[0]
        elif len(rows) == 1 and str(rows[0]["source"]) == "surface":
            row = rows[0]
        elif rows:
            scored = [
                (
                    _cosine(_unpack(item["definition_vector"], vector_array.size), vector_array),
                    item,
                )
                for item in rows
                if not definitions_contradict(str(item["definition"]), definition.definition)
            ]
            scored.sort(key=lambda pair: pair[0], reverse=True)
            if scored and scored[0][0] >= self.config.sense_merge:
                row = scored[0][1]
        if row is not None and str(row["definition"]).strip() == definition.definition:
            sense_id = int(row["id"])
            same_provenance = (
                float(row["confidence"]) == definition.confidence
                and str(row["source"]) == definition.source
                and (str(row["model"]) if row["model"] is not None else None)
                == definition.model
            )
            if same_provenance and definition.note is not None:
                current = conn.execute(
                    "SELECT note FROM sense_revisions WHERE id = ?",
                    (row["current_revision_id"],),
                ).fetchone()
                same_provenance = current is not None and current["note"] == definition.note
            if same_provenance:
                return sense_id
            revision_id = self._insert_revision(
                conn,
                sense_id=sense_id,
                definition=definition.definition,
                vector=vector,
                source=definition.source,
                model=definition.model,
                confidence=definition.confidence,
                observation_id=observation_id,
                observed_at=observed_at,
                now=now,
                note=definition.note,
            )
            conn.execute(
                "UPDATE senses SET current_revision_id = ?, source = ?, model = ?, "
                "confidence = ?, updated_at = ?, "
                "last_seen = MAX(COALESCE(last_seen, 0), ?) WHERE id = ?",
                (
                    revision_id,
                    definition.source,
                    definition.model,
                    definition.confidence,
                    now,
                    observed_at,
                    sense_id,
                ),
            )
            if changed is not None:
                changed.add(sense_id)
            self._emit_sense_event(conn, sense_id, lexicon_id, "sense.revised", now)
            return sense_id
        if row is None:
            return self._insert_sense(
                conn,
                term_id=term_id,
                definition=definition.definition,
                vector=vector,
                source=definition.source,
                model=definition.model,
                confidence=definition.confidence,
                observation_id=observation_id,
                observed_at=observed_at,
                now=now,
                lexicon_id=lexicon_id,
                note=definition.note,
                changed=changed,
            )
        sense_id = int(row["id"])
        revision_id = self._insert_revision(
            conn,
            sense_id=sense_id,
            definition=definition.definition,
            vector=vector,
            source=definition.source,
            model=definition.model,
            confidence=definition.confidence,
            observation_id=observation_id,
            observed_at=observed_at,
            now=now,
            note=definition.note,
        )
        conn.execute(
            "UPDATE senses SET current_revision_id = ?, definition = ?, definition_vector = ?, "
            "dim = ?, source = ?, model = ?, confidence = ?, updated_at = ?, last_seen = MAX(COALESCE(last_seen, 0), ?) "
            "WHERE id = ?",
            (
                revision_id,
                definition.definition,
                _pack(vector),
                len(vector),
                definition.source,
                definition.model,
                definition.confidence,
                now,
                observed_at,
                sense_id,
            ),
        )
        self._refresh_fts(
            conn, sense_id, lexicon_id, event_kind="sense.revised", now=now
        )
        changed.add(sense_id)
        return sense_id

    def _insert_sense(
        self,
        conn: sqlite3.Connection,
        *,
        term_id: int,
        definition: str,
        vector: Sequence[float],
        source: str,
        model: str | None,
        confidence: float,
        observation_id: int | None,
        observed_at: int,
        now: int,
        lexicon_id: str,
        note: str | None = None,
        changed: set[int] | None = None,
    ) -> int:
        cursor = conn.execute(
            "INSERT INTO senses "
            "(term_id, definition, definition_vector, dim, source, model, confidence, "
            " usage_count, context_count, created_at, updated_at, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?)",
            (
                term_id,
                definition,
                _pack(vector),
                len(vector),
                source,
                model,
                confidence,
                now,
                now,
                observed_at,
                observed_at,
            ),
        )
        sense_id = _last_row_id(cursor)
        if source != "surface":
            revision_id = self._insert_revision(
                conn,
                sense_id=sense_id,
                definition=definition,
                vector=vector,
                source=source,
                model=model,
                confidence=confidence,
                observation_id=observation_id,
                observed_at=observed_at,
                now=now,
                note=note,
            )
            conn.execute(
                "UPDATE senses SET current_revision_id = ? WHERE id = ?",
                (revision_id, sense_id),
            )
        self._refresh_fts(
            conn, sense_id, lexicon_id, event_kind="sense.created", now=now
        )
        if changed is not None:
            changed.add(sense_id)
        return sense_id

    def _insert_revision(
        self,
        conn: sqlite3.Connection,
        *,
        sense_id: int,
        definition: str,
        vector: Sequence[float],
        source: str,
        model: str | None,
        confidence: float,
        observation_id: int | None,
        observed_at: int,
        now: int,
        note: str | None,
    ) -> int:
        cursor = conn.execute(
            "INSERT INTO sense_revisions "
            "(sense_id, definition, definition_vector, dim, source, model, confidence, "
            " observation_id, observed_at, created_at, accepted, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (
                sense_id,
                definition,
                _pack(vector),
                len(vector),
                source,
                model,
                confidence,
                observation_id,
                observed_at,
                now,
                note,
            ),
        )
        return _last_row_id(cursor)

    def _refresh_fts(
        self,
        conn: sqlite3.Connection,
        sense_id: int,
        lexicon_id: str,
        *,
        event_kind: str = "sense.revised",
        now: int | None = None,
    ) -> None:
        row = conn.execute(
            "SELECT s.definition, t.display, t.id AS term_id "
            "FROM senses s JOIN terms t ON t.id = s.term_id WHERE s.id = ?",
            (sense_id,),
        ).fetchone()
        if row is None:
            return
        conn.execute("DELETE FROM sense_fts WHERE rowid = ?", (sense_id,))
        conn.execute(
            "INSERT INTO sense_fts (rowid, term, definition, lexicon_id, term_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (sense_id, str(row["display"]), str(row["definition"]), lexicon_id, int(row["term_id"])),
        )
        conn.execute(
            "INSERT INTO sense_vector_log (sense_id) VALUES (?)", (sense_id,)
        )
        self._emit_sense_event(
            conn, sense_id, lexicon_id, event_kind, now if now is not None else self._clock()
        )

    def _choose_sense(
        self,
        conn: sqlite3.Connection,
        term_id: int,
        context_vector: Sequence[float],
    ) -> tuple[int | None, float | None, str]:
        rows = conn.execute(
            "SELECT id, definition_vector, context_vector, context_count, source "
            "FROM senses WHERE term_id = ? ORDER BY id",
            (term_id,),
        ).fetchall()
        if not rows:
            return None, None, "none"
        context = np.asarray(context_vector, dtype=np.float32)
        if len(rows) == 1:
            row = rows[0]
            score = _cosine(context, _unpack(row["definition_vector"], context.size))
            if str(row["source"]) == "surface":
                return int(row["id"]), round(score, 4), "single"
            if score < self.config.sense_assign_min:
                return None, round(score, 4), "abstain"
            return int(row["id"]), round(score, 4), "single"
        best: tuple[float, int] | None = None
        second = -1.0
        for row in rows:
            definition_vector = _unpack(row["definition_vector"], context.size)
            definition_score = _cosine(context, definition_vector)
            if row["context_vector"] is not None and int(row["context_count"]) > 0:
                context_score = _cosine(context, _unpack(row["context_vector"], context.size))
                score = 0.75 * context_score + 0.25 * definition_score
            else:
                score = definition_score
            if best is None or score > best[0]:
                if best is not None:
                    second = best[0]
                best = (score, int(row["id"]))
            elif score > second:
                second = score
        if best is None:
            return None, None, "none"
        if best[0] < self.config.sense_assign_min:
            return None, round(best[0], 4), "abstain"
        if second >= 0 and best[0] - second < self.config.sense_margin_min:
            return None, round(best[0], 4), "ambiguous"
        return best[1], round(best[0], 4), "context"

    def _insert_occurrence(
        self,
        conn: sqlite3.Connection,
        *,
        observation_id: int,
        term_id: int,
        sense_id: int | None,
        item: _Occurrence,
        observed_at: int,
        similarity: float | None,
        assigned_by: str,
    ) -> None:
        conn.execute(
            "INSERT INTO occurrences "
            "(observation_id, term_id, sense_id, raw, count, timestamp_token, observed_at, "
            " context, similarity, assigned_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                observation_id,
                term_id,
                sense_id,
                item.display,
                item.count,
                minute_token(observed_at),
                observed_at,
                item.context,
                similarity,
                assigned_by,
            ),
        )

    def _record_usage(
        self,
        conn: sqlite3.Connection,
        *,
        term_id: int,
        sense_id: int | None,
        item: _Occurrence,
        observed_at: int,
        context_vector: Sequence[float],
        now: int,
        lexicon_id: str,
    ) -> None:
        conn.execute(
            "INSERT INTO term_minutes (term_id, minute, count) VALUES (?, ?, ?) "
            "ON CONFLICT(term_id, minute) DO UPDATE SET count = count + excluded.count",
            (term_id, minute_token(observed_at), item.count),
        )
        conn.execute(
            "INSERT INTO term_stats (term_id, count, first_seen, last_seen, updated_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(term_id) DO UPDATE SET count = term_stats.count + excluded.count, "
            "first_seen = MIN(COALESCE(term_stats.first_seen, excluded.first_seen), excluded.first_seen), "
            "last_seen = MAX(COALESCE(term_stats.last_seen, excluded.last_seen), excluded.last_seen), "
            "updated_at = excluded.updated_at",
            (term_id, item.count, observed_at, observed_at, now),
        )
        if sense_id is None:
            return
        new_count = item.count
        conn.execute(
            "UPDATE senses SET usage_count = usage_count + ?, "
            "last_seen = MAX(COALESCE(last_seen, 0), ?), updated_at = ? WHERE id = ?",
            (new_count, observed_at, now, sense_id),
        )
        row = conn.execute(
            "SELECT context_vector, context_count FROM senses WHERE id = ?", (sense_id,)
        ).fetchone()
        if row is None:
            return
        previous = int(row["context_count"]) if row["context_count"] is not None else 0
        vector = np.asarray(context_vector, dtype=np.float32)
        v_norm = float(np.linalg.norm(vector))
        if v_norm > 0:
            vector = vector / v_norm
        if previous > 0 and row["context_vector"] is not None:
            old = _unpack(row["context_vector"], vector.size)
            old_norm = float(np.linalg.norm(old))
            if old_norm > 0:
                old = old / old_norm
            merged = old * previous + vector * new_count
            norm = float(np.linalg.norm(merged))
            if norm > 0:
                merged = merged / norm
        else:
            merged = vector
        conn.execute(
            "UPDATE senses SET context_vector = ?, context_count = ? WHERE id = ?",
            (_pack(merged), previous + new_count, sense_id),
        )

    def _build_clarification_cache(
        self, conn: sqlite3.Connection, lexicon_id: str, last_seq: int
    ) -> _ClarificationCache:
        rows = conn.execute(
            "SELECT s.id, s.term_id, s.definition, s.definition_vector, t.display "
            "FROM senses s JOIN terms t ON t.id = s.term_id "
            "WHERE t.lexicon_id = ? AND s.source != 'surface' ORDER BY s.id",
            (lexicon_id,),
        ).fetchall()
        if not rows:
            return _ClarificationCache(
                last_seq=last_seq,
                ids=np.zeros(0, dtype=np.int64),
                term_ids=np.zeros(0, dtype=np.int64),
                displays=[],
                definitions=[],
                vectors=np.zeros((0, 0), dtype=np.float32),
                positions={},
                count=0,
                capacity=0,
            )
        matrix = np.stack(
            [np.frombuffer(row["definition_vector"], dtype=np.float32) for row in rows]
        ).astype(np.float32, copy=False)
        norms = np.linalg.norm(matrix, axis=1)
        norms[norms == 0] = 1.0
        matrix = matrix / norms[:, None]
        count = len(rows)
        capacity = max(64, count)
        ids = np.zeros(capacity, dtype=np.int64)
        term_ids = np.zeros(capacity, dtype=np.int64)
        vectors = np.zeros((capacity, matrix.shape[1]), dtype=np.float32)
        ids[:count] = [int(row["id"]) for row in rows]
        term_ids[:count] = [int(row["term_id"]) for row in rows]
        vectors[:count] = matrix
        return _ClarificationCache(
            last_seq=last_seq,
            ids=ids,
            term_ids=term_ids,
            displays=[str(row["display"]) for row in rows],
            definitions=[str(row["definition"]) for row in rows],
            vectors=vectors,
            positions={int(sense_id): index for index, sense_id in enumerate(ids[:count])},
            count=count,
            capacity=capacity,
        )

    def _clarification_state(
        self, conn: sqlite3.Connection, lexicon_id: str
    ) -> _ClarificationCache:
        max_seq = int(
            conn.execute("SELECT COALESCE(MAX(seq), 0) FROM sense_vector_log").fetchone()[0]
        )
        count = int(
            conn.execute(
                "SELECT COUNT(*) FROM senses s JOIN terms t ON t.id = s.term_id "
                "WHERE t.lexicon_id = ? AND s.source != 'surface'",
                (lexicon_id,),
            ).fetchone()[0]
        )
        with self._clarify_lock:
            state = self._clarify_cache.get(lexicon_id)
            if state is not None and state.last_seq == max_seq and state.count == count:
                return state
            if state is not None and state.last_seq <= max_seq:
                changed = conn.execute(
                    "SELECT DISTINCT sense_id FROM sense_vector_log WHERE seq > ? "
                    "ORDER BY seq",
                    (state.last_seq,),
                ).fetchall()
                changed_ids = [int(row["sense_id"]) for row in changed]
                rows: list[dict[str, Any]] = []
                for start in range(0, len(changed_ids), 300):
                    chunk = changed_ids[start:start + 300]
                    marks = ",".join("?" for _ in chunk)
                    found = conn.execute(
                        "SELECT s.id, s.term_id, s.definition, s.definition_vector, t.display "
                        "FROM senses s JOIN terms t ON t.id = s.term_id "
                        f"WHERE s.id IN ({marks}) AND t.lexicon_id = ? "
                        "AND s.source != 'surface'",
                        (*chunk, lexicon_id),
                    ).fetchall()
                    rows.extend(dict(row) for row in found)
                new_ids: list[int] = []
                new_terms: list[int] = []
                new_displays: list[str] = []
                new_definitions: list[str] = []
                new_vectors: list[np.ndarray] = []
                for row in rows:
                    vector = np.frombuffer(row["definition_vector"], dtype=np.float32)
                    norm = float(np.linalg.norm(vector))
                    if norm > 0:
                        vector = vector / norm
                    sense_id = int(row["id"])
                    position = state.positions.get(sense_id)
                    if position is not None:
                        state.vectors[position] = vector
                        state.term_ids[position] = int(row["term_id"])
                        state.displays[position] = str(row["display"])
                        state.definitions[position] = str(row["definition"])
                    else:
                        new_ids.append(sense_id)
                        new_terms.append(int(row["term_id"]))
                        new_displays.append(str(row["display"]))
                        new_definitions.append(str(row["definition"]))
                        new_vectors.append(vector)
                if new_ids:
                    start = state.count
                    required = start + len(new_ids)
                    if required > state.capacity:
                        capacity = max(required, max(64, state.capacity * 2))
                        dim = int(new_vectors[0].size)
                        ids = np.zeros(capacity, dtype=np.int64)
                        term_ids = np.zeros(capacity, dtype=np.int64)
                        vectors = np.zeros((capacity, dim), dtype=np.float32)
                        if state.capacity:
                            ids[:start] = state.ids[:start]
                            term_ids[:start] = state.term_ids[:start]
                            vectors[:start] = state.vectors[:start]
                        state.ids = ids
                        state.term_ids = term_ids
                        state.vectors = vectors
                        state.capacity = capacity
                    state.ids[start:required] = np.asarray(new_ids, dtype=np.int64)
                    state.term_ids[start:required] = np.asarray(new_terms, dtype=np.int64)
                    state.vectors[start:required] = np.stack(new_vectors)
                    state.displays.extend(new_displays)
                    state.definitions.extend(new_definitions)
                    for offset, sense_id in enumerate(new_ids):
                        state.positions[sense_id] = start + offset
                    state.count = required
                state.last_seq = max_seq
                if state.count == count:
                    return state
            state = self._build_clarification_cache(conn, lexicon_id, max_seq)
            self._clarify_cache[lexicon_id] = state
            return state

    def _create_clarifications(
        self,
        conn: sqlite3.Connection,
        lexicon_id: str,
        changed: set[int],
        now: int,
        warnings: list[str],
    ) -> None:
        if not changed:
            return
        owner_row = conn.execute(
            "SELECT owner_id FROM lexicons WHERE id = ?", (lexicon_id,)
        ).fetchone()
        if owner_row is None:
            return
        owner_id = str(owner_row["owner_id"])
        self._expire_stale_clarifications(conn, owner_id, now, limit=50)
        open_row = conn.execute(
            "SELECT COUNT(*) AS n FROM clarifications WHERE status = 'open' AND owner_id = ?",
            (str(owner_row["owner_id"]),),
        ).fetchone()
        open_count = int(open_row["n"])
        if open_count >= MAX_OPEN_CLARIFICATIONS:
            warnings.append(
                "The clarification queue is full; new near-duplicate pairs were not queued."
            )
            return
        with self._clarify_lock:
            state = self._clarification_state(conn, lexicon_id)
            if state.count < 2:
                return
            state_count = state.count
            state_ids = state.ids[:state_count].copy()
            state_term_ids = state.term_ids[:state_count].copy()
            state_vectors = state.vectors[:state_count].copy()
            state_displays = list(state.displays[:state_count])
            state_definitions = list(state.definitions[:state_count])
            state_positions = dict(state.positions)
        created = 0
        for changed_id in changed:
            position = state_positions.get(int(changed_id))
            if position is None:
                continue
            target_display = state_displays[position]
            if target_display.strip() == "":
                continue
            target_term = int(state_term_ids[position])
            target_vector = state_vectors[position]
            scores = state_vectors @ target_vector
            eligible = (
                (state_ids != int(changed_id))
                & (state_term_ids != target_term)
                & (scores >= self.config.clarify_min)
            )
            indices = np.flatnonzero(eligible)
            if not indices.size:
                continue
            order = indices[np.argsort(-scores[indices], kind="stable")][:3]
            candidates = [
                (
                    float(scores[index]),
                    int(state_ids[int(index)]),
                    str(state_displays[int(index)]),
                    str(state_definitions[int(index)]),
                )
                for index in order
            ]
            for _, other_id, other_display, other_definition in candidates:
                if definitions_contradict(
                    str(state_definitions[position]), other_definition
                ):
                    continue
                pair = tuple(sorted((int(changed_id), other_id)))
                if self._clarification_exists(conn, pair[0], pair[1]):
                    continue
                if self._relation_exists(conn, pair[0], pair[1]):
                    continue
                question = (
                    f'Do "{target_display}" and "{other_display}" mean the same thing '
                    "to you here? If not, what separates them?"
                )
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO clarifications "
                    "(owner_id, lexicon_id, a_sense_id, b_sense_id, question, status, created_at) "
                    "VALUES ((SELECT owner_id FROM lexicons WHERE id = ?), ?, ?, ?, ?, 'open', ?)",
                    (lexicon_id, lexicon_id, pair[0], pair[1], question, now),
                )
                inserted = int(cursor.rowcount or 0)
                created += inserted
                if inserted:
                    self._emit_language_event(
                        conn,
                        lexicon_id,
                        "clarification.opened",
                        term_id=target_term,
                        sense_id=int(changed_id),
                        payload={
                            "clarification_id": _last_row_id(cursor),
                            "a_sense_id": pair[0],
                            "b_sense_id": pair[1],
                            "a_term": target_display,
                            "b_term": other_display,
                            "question": question,
                        },
                        now=now,
                    )
                if open_count + created >= MAX_OPEN_CLARIFICATIONS:
                    warnings.append(
                        "The clarification queue reached its cap; remaining pairs were not queued."
                    )
                    return

    def _clarification_exists(self, conn: sqlite3.Connection, a: int, b: int) -> bool:
        row = conn.execute(
            "SELECT status, resolved_at FROM clarifications "
            "WHERE a_sense_id = ? AND b_sense_id = ? ORDER BY id DESC LIMIT 1",
            (a, b),
        ).fetchone()
        if row is None:
            return False
        if str(row["status"]) == "open" or row["resolved_at"] is None:
            return True
        newest = conn.execute(
            "SELECT MAX(created_at) AS at FROM sense_revisions WHERE sense_id IN (?, ?)",
            (a, b),
        ).fetchone()
        return not (
            newest is not None
            and newest["at"] is not None
            and int(newest["at"]) > int(row["resolved_at"])
        )

    def _relation_exists(self, conn: sqlite3.Connection, a: int, b: int) -> bool:
        row = conn.execute(
            "SELECT created_at FROM sense_relations "
            "WHERE a_sense_id = ? AND b_sense_id = ? ORDER BY created_at DESC LIMIT 1",
            (a, b),
        ).fetchone()
        if row is None:
            return False
        newest = conn.execute(
            "SELECT MAX(created_at) AS at FROM sense_revisions WHERE sense_id IN (?, ?)",
            (a, b),
        ).fetchone()
        return not (
            newest is not None
            and newest["at"] is not None
            and int(newest["at"]) > int(row["created_at"])
        )

    # -- explicit definition ----------------------------------------------------

    def define(
        self,
        *,
        owner: Any,
        scope: str = "human",
        model: Any = None,
        term: Any,
        definition: Any,
        source: str | None = None,
        confidence: Any = None,
        observed_at: Any = None,
        note: Any = None,
        mode: str = "auto",
        sense_id: int | None = None,
        principal: Principal | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        mode_value = str(mode or "auto").lower()
        if mode_value not in {"auto", "update", "new"}:
            raise ValidationError("mode must be auto, update, or new")
        if sense_id is not None:
            try:
                sense_id = int(sense_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError("sense_id must be an integer") from exc
            if sense_id <= 0:
                raise ValidationError("sense_id must be positive")
        scope_value = str(scope or "human").lower()
        if scope_value not in {"human", "agent"}:
            raise ValidationError("definitions are written to a human or agent lexicon, not a collated view")
        if principal is not None:
            if not principal.is_master and principal.owner_id != owner_id:
                raise ForbiddenError("This credential belongs to another owner")
            if principal.kind == "agent":
                if scope_value != "agent":
                    raise ForbiddenError("An agent credential cannot write the human lane")
                if principal.model is not None and model and str(model) != principal.model:
                    raise ForbiddenError("An agent credential cannot write another model's lane")
                model = principal.model
            elif principal.kind == "human" and scope_value != "human":
                raise ForbiddenError("A human credential cannot write an agent lane")
        if scope_value == "agent":
            model_value = _validate_model(model)
            default_source = "agent"
        else:
            if model not in (None, ""):
                raise ValidationError("model is only valid for an agent lexicon")
            model_value = None
            default_source = "manual"
        try:
            norm = normalize_term(term)
        except ValueError as exc:
            raise ValidationError(f"invalid term: {exc}") from exc
        display = normalize_surface(str(term))
        definition_text = _clean_definition(definition)
        source_value = str(source or default_source).strip().lower()
        if source_value not in EXTERNAL_DEFINITION_SOURCES:
            raise ValidationError("definition source must be manual, agent, or import")
        _check_definition_source(principal, source_value)
        confidence_value = _confidence(confidence, 0.9 if source_value == "manual" else 0.8)
        note_value = _clean_note(note) if note is not None else None
        observed_at_value = parse_timestamp(observed_at)
        now = self._clock()
        vector = self.models.embed([definition_text], kind="definition")[0]
        with self.db.transaction():
            conn = self.db.connection()
            _ensure_credential_active(conn, principal)
            self._ensure_owner(conn, owner_id, None)
            lexicon_id = self._ensure_lexicon(conn, owner_id, scope_value, model_value)
            term_id = self._ensure_term(conn, lexicon_id, norm, display, now)
            candidate = _Definition(
                term=display,
                term_norm=norm,
                term_display=display,
                definition=definition_text,
                confidence=confidence_value,
                source=source_value,
                model=model_value if source_value == "agent" else None,
                note=note_value,
            )
            changed: set[int] = set()
            self._guard_term_contention(
                conn,
                owner_id,
                norm,
                actor_kind=scope_value,
                actor_model=model_value,
                principal=principal,
                now=now,
            )
            sense_id = self._apply_definition(
                conn,
                term_id=term_id,
                lexicon_id=lexicon_id,
                definition=candidate,
                vector=vector,
                observation_id=None,
                observed_at=observed_at_value,
                now=now,
                changed=changed,
                mode=mode_value,
                sense_id=sense_id,
            )
            self._record_term_contention(
                conn,
                owner_id,
                norm,
                actor_kind=scope_value,
                actor_model=model_value,
                principal=principal,
                now=now,
            )
            if changed:
                self._create_clarifications(conn, lexicon_id, changed, now, [])
            conn.execute("UPDATE lexicons SET updated_at = ? WHERE id = ?", (now, lexicon_id))
            self.db.bump_epoch()
            return {
                "owner_id": owner_id,
                "lexicon_id": lexicon_id,
                "term_id": term_id,
                "sense_id": sense_id,
                "changed": bool(changed),
                "mode": mode_value,
                "source": source_value,
            }

    # -- approval ---------------------------------------------------------------

    def _approval_actor(self, principal: Principal | None) -> str:
        if principal is None or principal.is_master:
            return "owner"
        if principal.kind == "human":
            return "human:" + (principal.credential_id or principal.owner_id or "owner")
        raise ForbiddenError("An agent credential cannot approve or withdraw a definition")

    def _validate_focus_sense(
        self, conn: sqlite3.Connection, owner_id: str, sense_id: int
    ) -> dict[str, Any]:
        from .semantics_gate import SEMANTIC_INSTALL

        if self.config.semantics == "off":
            raise SemanticUnavailable(
                "Approval requires the semantic layer",
                hint=f"Enable ATWINTOLOGY_SEMANTICS and install {SEMANTIC_INSTALL}.",
            )
        try:
            from .semantics import validate_conn
        except ImportError as exc:
            raise SemanticUnavailable(
                "Approval requires the semantic extra",
                hint=f"Install it with {SEMANTIC_INSTALL}.",
            ) from exc

        return validate_conn(
            conn,
            owner_id,
            iri_base=self.config.iri_base,
            focus_sense_ids=[int(sense_id)],
            include_occurrences=False,
        )

    def _approval_event_lexicon(
        self, conn: sqlite3.Connection, owner_id: str, target_lexicon_id: str
    ) -> str:
        row = conn.execute(
            "SELECT kind FROM lexicons WHERE id = ?", (target_lexicon_id,)
        ).fetchone()
        if row is not None and str(row["kind"]) == "human":
            return target_lexicon_id
        return self._ensure_lexicon(conn, owner_id, "human", None)

    def _record_approval(
        self,
        conn: sqlite3.Connection,
        *,
        owner_id: str,
        sense_id: int,
        revision_id: int | None,
        decision: str,
        approver: str,
        note: str | None,
        now: int,
        report: dict[str, Any] | None,
    ) -> int:
        cursor = conn.execute(
            "INSERT INTO sense_approvals "
            "(owner_id, sense_id, revision_id, decision, approver, note, "
            "validation_digest, validation_triples, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                owner_id,
                sense_id,
                revision_id,
                decision,
                approver,
                note,
                report["digest"] if report is not None else None,
                int(report["triples"]) if report is not None else None,
                now,
            ),
        )
        return _last_row_id(cursor)

    def approve(
        self,
        *,
        owner: Any,
        sense_id: int,
        revision_id: int | None = None,
        withdraw: bool = False,
        note: Any = None,
        principal: Principal | None = None,
    ) -> dict[str, Any]:
        """Approve one exact revision as governed, or withdraw a prior approval."""
        owner_id = _validate_owner(owner)
        if principal is not None:
            if not principal.is_master and principal.owner_id != owner_id:
                raise ForbiddenError("This credential belongs to another owner")
            if principal.kind == "agent":
                raise ForbiddenError("An agent credential cannot approve or withdraw a definition")
        try:
            sense_id = int(sense_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError("sense_id must be an integer") from exc
        if sense_id <= 0:
            raise ValidationError("sense_id must be positive")
        if withdraw and revision_id is not None:
            raise ValidationError("withdraw does not take a revision_id")
        if revision_id is not None:
            try:
                revision_id = int(revision_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError("revision_id must be an integer") from exc
            if revision_id <= 0:
                raise ValidationError("revision_id must be positive")
        note_value = _clean_note(note) if note is not None else None
        now = self._clock()
        approver = self._approval_actor(principal)
        with self.db.transaction():
            conn = self.db.connection()
            _ensure_credential_active(conn, principal)
            row = conn.execute(
                "SELECT s.id, s.term_id, s.current_revision_id, s.definition, s.source, "
                "s.approved_revision_id, t.lexicon_id, t.display, l.kind AS lexicon_kind "
                "FROM senses s JOIN terms t ON t.id = s.term_id "
                "JOIN lexicons l ON l.id = t.lexicon_id "
                "WHERE s.id = ? AND l.owner_id = ?",
                (sense_id, owner_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("That sense does not belong to this owner")
            target_lexicon = str(row["lexicon_id"])
            event_lexicon = self._approval_event_lexicon(conn, owner_id, target_lexicon)
            if withdraw:
                previous = row["approved_revision_id"]
                if previous is None:
                    raise ConflictError("That sense has no approved revision to withdraw")
                previous_definition = conn.execute(
                    "SELECT definition FROM sense_revisions WHERE id = ?",
                    (int(previous),),
                ).fetchone()
                approval_id = self._record_approval(
                    conn,
                    owner_id=owner_id,
                    sense_id=sense_id,
                    revision_id=None,
                    decision="withdraw",
                    approver=approver,
                    note=note_value,
                    now=now,
                    report=None,
                )
                conn.execute(
                    "UPDATE senses SET approved_revision_id = NULL, approved_at = ?, "
                    "approved_by = ? WHERE id = ?",
                    (now, approver, sense_id),
                )
                self._emit_language_event(
                    conn,
                    event_lexicon,
                    "sense.withdrawn",
                    payload={
                        "sense_id": sense_id,
                        "previous_revision_id": int(previous),
                        "definition": (
                            str(previous_definition["definition"])
                            if previous_definition is not None
                            else ""
                        ),
                        "approver": approver,
                        "note": note_value,
                        "target_lexicon_id": target_lexicon,
                    },
                    now=now,
                    term_id=int(row["term_id"]),
                    sense_id=sense_id,
                    revision_id=int(previous),
                    actor_kind="human",
                    actor_model=None,
                    actor_credential_id=(
                        principal.credential_id
                        if principal is not None and not principal.is_master
                        else None
                    ),
                )
                self.db.bump_epoch()
                return {
                    "owner_id": owner_id,
                    "sense_id": sense_id,
                    "term": str(row["display"]),
                    "revision_id": None,
                    "previous_revision_id": int(previous),
                    "decision": "withdraw",
                    "approved": False,
                    "withdrawn": True,
                    "approval_id": approval_id,
                    "approver": approver,
                    "created_at": now,
                    "note": note_value,
                }
            if revision_id is not None:
                target_revision: int | None = int(revision_id)
            elif row["current_revision_id"] is not None:
                target_revision = int(row["current_revision_id"])
            else:
                target_revision = None
            if target_revision is None:
                raise ValidationError(
                    "This sense is provisional and has no definition revision to approve"
                )
            revision = conn.execute(
                "SELECT id, sense_id, definition, source FROM sense_revisions WHERE id = ?",
                (target_revision,),
            ).fetchone()
            if revision is None or int(revision["sense_id"]) != sense_id:
                raise NotFoundError("That revision does not belong to this sense")
            if not str(revision["definition"]).strip():
                raise ValidationError("A definition with no text cannot be approved")
            report = self._validate_focus_sense(conn, owner_id, sense_id)
            if not report["conforms"]:
                raise ValidationFailedError(report)
            if row["approved_revision_id"] == target_revision:
                existing = conn.execute(
                    "SELECT id, approver, created_at FROM sense_approvals "
                    "WHERE sense_id = ? AND revision_id = ? AND decision = 'approve' "
                    "ORDER BY id DESC LIMIT 1",
                    (sense_id, target_revision),
                ).fetchone()
                if existing is not None:
                    return {
                        "owner_id": owner_id,
                        "sense_id": sense_id,
                        "term": str(row["display"]),
                        "revision_id": target_revision,
                        "decision": "approve",
                        "approved": True,
                        "withdrawn": False,
                        "approval_id": int(existing["id"]),
                        "approver": str(existing["approver"]),
                        "created_at": int(existing["created_at"]),
                        "note": note_value,
                        "idempotent": True,
                    }
            approval_id = self._record_approval(
                conn,
                owner_id=owner_id,
                sense_id=sense_id,
                revision_id=target_revision,
                decision="approve",
                approver=approver,
                note=note_value,
                now=now,
                report=report,
            )
            conn.execute(
                "UPDATE senses SET approved_revision_id = ?, approved_at = ?, "
                "approved_by = ? WHERE id = ?",
                (target_revision, now, approver, sense_id),
            )
            self._emit_language_event(
                conn,
                event_lexicon,
                "sense.approved",
                payload={
                    "sense_id": sense_id,
                    "revision_id": target_revision,
                    "definition": str(revision["definition"]),
                    "source": str(revision["source"]),
                    "approver": approver,
                    "note": note_value,
                    "validation_digest": report["digest"],
                    "validation_triples": int(report["triples"]),
                    "target_lexicon_id": target_lexicon,
                },
                now=now,
                term_id=int(row["term_id"]),
                sense_id=sense_id,
                revision_id=target_revision,
                actor_kind="human",
                actor_model=None,
                actor_credential_id=(
                    principal.credential_id
                    if principal is not None and not principal.is_master
                    else None
                ),
            )
            self.db.bump_epoch()
            return {
                "owner_id": owner_id,
                "sense_id": sense_id,
                "term": str(row["display"]),
                "revision_id": target_revision,
                "decision": "approve",
                "approved": True,
                "withdrawn": False,
                "approval_id": approval_id,
                "approver": approver,
                "created_at": now,
                "note": note_value,
                "definition": str(revision["definition"]),
                "source": str(revision["source"]),
                "validation": report,
            }

    def list_approvals(
        self,
        owner: Any,
        *,
        sense_id: int | None = None,
        limit: int = 100,
        principal: Principal | None = None,
    ) -> list[dict[str, Any]]:
        owner_id = _validate_owner(owner)
        self._check_owner_read(principal, owner_id)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValidationError("limit must be an integer")
        if not 1 <= limit <= 500:
            raise ValidationError("limit must be between 1 and 500")
        clauses = ["a.owner_id = ?"]
        params: list[Any] = [owner_id]
        if sense_id is not None:
            try:
                sense_value = int(sense_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError("sense_id must be an integer") from exc
            clauses.append("a.sense_id = ?")
            params.append(sense_value)
        params.append(limit)
        rows = self.db.connection().execute(
            "SELECT a.id, a.owner_id, a.sense_id, a.revision_id, a.decision, a.approver, "
            "a.note, a.validation_digest, a.validation_triples, a.created_at, "
            "t.id AS term_id, t.norm, t.display "
            "FROM sense_approvals a JOIN senses s ON s.id = a.sense_id "
            "JOIN terms t ON t.id = s.term_id WHERE "
            + " AND ".join(clauses)
            + " ORDER BY a.id DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [dict(row) for row in rows]

    # -- clarification ----------------------------------------------------------

    def _expire_stale_clarifications(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        now: int,
        limit: int = 50,
    ) -> int:
        if (
            self.config.governance != "current"
            or self.config.clarify_auto_expire_days <= 0
        ):
            return 0
        days = self.config.clarify_auto_expire_days
        cutoff = now - days * 86_400_000
        rows = conn.execute(
            "SELECT id, lexicon_id, a_sense_id, b_sense_id FROM clarifications "
            "WHERE owner_id = ? AND status = 'open' AND created_at <= ? "
            "ORDER BY created_at ASC, id ASC LIMIT ?",
            (owner_id, cutoff, max(1, min(int(limit), 200))),
        ).fetchall()
        for row in rows:
            note = (
                f"Auto-expired after {days} days in current mode; no human answer "
                "was recorded."
            )
            conn.execute(
                "UPDATE clarifications SET status = 'dismissed', note = ?, resolved_at = ? "
                "WHERE id = ?",
                (note, now, int(row["id"])),
            )
            self._emit_language_event(
                conn,
                str(row["lexicon_id"]),
                "clarification.dismissed",
                payload={
                    "clarification_id": int(row["id"]),
                    "a_sense_id": int(row["a_sense_id"]),
                    "b_sense_id": int(row["b_sense_id"]),
                    "note": note,
                    "auto_expired": True,
                },
                now=now,
                actor_kind="system",
                actor_model="current-mode",
                actor_credential_id="policy:clarify-auto-expire",
            )
        return len(rows)

    def expire_clarifications(
        self,
        owner: Any,
        *,
        principal: Principal | None = None,
        limit: int = 50,
        now: int | None = None,
    ) -> dict[str, Any]:
        owner_id = _validate_owner(owner)
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        if (
            self.config.governance != "current"
            or self.config.clarify_auto_expire_days <= 0
        ):
            return {
                "owner_id": owner_id,
                "expired": 0,
                "days": self.config.clarify_auto_expire_days,
            }
        current = self._clock() if now is None else int(now)
        with self.db.transaction():
            conn = self.db.connection()
            expired = self._expire_stale_clarifications(
                conn, owner_id, current, limit=limit
            )
            if expired:
                self.db.bump_epoch()
        return {
            "owner_id": owner_id,
            "expired": expired,
            "days": self.config.clarify_auto_expire_days,
        }

    def list_clarifications(
        self,
        owner: Any,
        *,
        status: str = "open",
        limit: int = 50,
        principal: Principal | None = None,
    ) -> list[dict[str, Any]]:
        owner_id = _validate_owner(owner)
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        status_value = str(status or "open").lower()
        if status_value not in {"open", "resolved", "dismissed", "all"}:
            raise ValidationError("status must be open, resolved, dismissed, or all")
        if status_value in {"open", "all"}:
            self.expire_clarifications(owner, principal=principal, limit=50)
        limit = max(1, min(int(limit), 200))
        clauses = ["c.owner_id = ?"]
        params: list[Any] = [owner_id]
        if status_value != "all":
            clauses.append("c.status = ?")
            params.append(status_value)
        rows = self.db.connection().execute(
            "SELECT c.id, c.owner_id, c.lexicon_id, c.question, c.status, c.resolution, "
            "c.note, c.created_at, c.resolved_at, "
            "sa.id AS a_sense_id, sa.definition AS a_definition, ta.id AS a_term_id, "
            "ta.display AS a_term, sa.definition_vector AS a_vector, "
            "sb.id AS b_sense_id, sb.definition AS b_definition, tb.id AS b_term_id, "
            "tb.display AS b_term, sb.definition_vector AS b_vector "
            "FROM clarifications c "
            "JOIN senses sa ON sa.id = c.a_sense_id JOIN terms ta ON ta.id = sa.term_id "
            "JOIN senses sb ON sb.id = c.b_sense_id JOIN terms tb ON tb.id = sb.term_id "
            "WHERE " + " AND ".join(clauses) + " ORDER BY c.created_at DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            record = dict(row)
            a_vector = record.pop("a_vector")
            b_vector = record.pop("b_vector")
            if a_vector and b_vector:
                record["similarity"] = round(
                    _cosine(
                        np.frombuffer(a_vector, dtype=np.float32),
                        np.frombuffer(b_vector, dtype=np.float32),
                    ),
                    4,
                )
            else:
                record["similarity"] = None
            result.append(record)
        return result

    def answer_clarification(
        self,
        clarification_id: int,
        *,
        resolution: str,
        note: Any = None,
        principal: Principal | None = None,
        client_id: Any = None,
    ) -> dict[str, Any]:
        resolution_value = str(resolution or "").lower()
        if resolution_value not in {"same", "different", "dismiss"}:
            raise ValidationError("resolution must be same, different, or dismiss")
        note_value = _clean_note(note) if note is not None else None
        now = self._clock()
        with self.db.transaction():
            conn = self.db.connection()
            row = conn.execute(
                "SELECT c.id, c.owner_id, c.lexicon_id, c.status, c.a_sense_id, c.b_sense_id, "
                "sa.definition_vector AS a_vector, sb.definition_vector AS b_vector "
                "FROM clarifications c JOIN senses sa ON sa.id = c.a_sense_id "
                "JOIN senses sb ON sb.id = c.b_sense_id WHERE c.id = ?",
                (clarification_id,),
            ).fetchone()
            if row is None:
                raise NotFoundError("Clarification not found")
            if (
                principal is not None
                and not principal.is_master
                and principal.owner_id != str(row["owner_id"])
            ):
                raise ForbiddenError("This credential belongs to another owner")
            if str(row["status"]) != "open":
                raise ConflictError("Clarification is already resolved")
            if principal is not None and principal.kind == "agent":
                if self.config.governance != "current":
                    raise ForbiddenError(
                        "An agent credential cannot resolve a distinction in steward mode"
                    )
                if resolution_value not in {"same", "dismiss"}:
                    raise ForbiddenError(
                        "An agent credential may resolve a distinction as same or dismiss"
                    )
                self.require_agent_sync(
                    owner=str(row["owner_id"]),
                    principal=principal,
                    client_id=client_id,
                )
                a_vector = row["a_vector"]
                b_vector = row["b_vector"]
                similarity = (
                    _cosine(
                        np.frombuffer(a_vector, dtype=np.float32),
                        np.frombuffer(b_vector, dtype=np.float32),
                    )
                    if a_vector is not None and b_vector is not None
                    else 0.0
                )
                if similarity < self.config.clarify_agent_min:
                    raise ForbiddenError(
                        "An agent credential can resolve only a high-similarity distinction",
                        hint=(
                            f"Similarity {similarity:.3f} is below "
                            f"{self.config.clarify_agent_min:.3f}; ask a human."
                        ),
                    )
            actor_kind = (
                str(principal.kind) if principal is not None else "human"
            )
            actor_credential = (
                principal.credential_id
                if principal is not None and principal.credential_id
                else ("master" if principal is not None and principal.is_master else "open")
            )
            if resolution_value == "dismiss":
                conn.execute(
                    "UPDATE clarifications SET status = 'dismissed', note = ?, resolved_at = ? "
                    "WHERE id = ?",
                    (note_value, now, clarification_id),
                )
                self._emit_language_event(
                    conn,
                    str(row["lexicon_id"]),
                    "clarification.dismissed",
                    payload={
                        "clarification_id": int(clarification_id),
                        "a_sense_id": int(row["a_sense_id"]),
                        "b_sense_id": int(row["b_sense_id"]),
                        "note": note_value,
                    },
                    now=now,
                    actor_kind=actor_kind,
                    actor_credential_id=actor_credential,
                )
            else:
                kind = "equivalent" if resolution_value == "same" else "contrast"
                a, b = sorted((int(row["a_sense_id"]), int(row["b_sense_id"])))
                relation_cursor = conn.execute(
                    "INSERT OR IGNORE INTO sense_relations "
                    "(a_sense_id, b_sense_id, kind, note, created_at) VALUES (?, ?, ?, ?, ?)",
                    (a, b, kind, note_value, now),
                )
                conn.execute(
                    "UPDATE clarifications SET status = 'resolved', resolution = ?, note = ?, "
                    "resolved_at = ? WHERE id = ?",
                    (resolution_value, note_value, now, clarification_id),
                )
                self._emit_language_event(
                    conn,
                    str(row["lexicon_id"]),
                    "clarification.resolved",
                    payload={
                        "clarification_id": int(clarification_id),
                        "a_sense_id": a,
                        "b_sense_id": b,
                        "resolution": resolution_value,
                        "note": note_value,
                    },
                    now=now,
                    actor_kind=actor_kind,
                    actor_credential_id=actor_credential,
                )
                if relation_cursor.rowcount:
                    self._emit_language_event(
                        conn,
                        str(row["lexicon_id"]),
                        "relation.created",
                        payload={
                            "a_sense_id": a,
                            "b_sense_id": b,
                            "kind": kind,
                            "note": note_value,
                        },
                        now=now,
                        actor_kind=actor_kind,
                        actor_credential_id=actor_credential,
                    )
            self.db.bump_epoch()
        return {
            "id": clarification_id,
            "status": "dismissed" if resolution_value == "dismiss" else "resolved",
            "resolution": resolution_value if resolution_value != "dismiss" else None,
            "note": note_value,
        }


def _clean_note(value: Any) -> str:
    if not isinstance(value, str):
        raise ValidationError("note must be a string")
    if has_control(value, allow_whitespace=True):
        raise ValidationError("note contains a control character")
    cleaned = re.sub(r"\s+", " ", value).strip()
    if len(cleaned) > MAX_NOTE_CHARS:
        raise ValidationError(f"note is longer than {MAX_NOTE_CHARS} characters")
    return cleaned


def _stem(display: str) -> str | None:
    from .tokenize import stem_hint

    try:
        return stem_hint(normalize_term(display)) or None
    except ValueError:
        return None


_EXTRACTION_SYSTEM = (
    "You maintain a private, evolving lexicon for one person and their agents. "
    "Read one utterance and identify the words or short phrases whose meaning is doing work in it. "
    "Return only JSON: {\"terms\":[{\"term\":\"...\",\"definition\":\"...\",\"confidence\":0.0}]}. "
    "Each definition must state what the speaker means in this usage, in at most 28 words, "
    "grounded only in the utterance. Do not write etymology, trivia, or synonym lists. "
    "Use exact surface strings from the utterance, including slang and code identifiers. "
    "Do not invent terms. Return at most 8 terms. If nothing is defensible, return {\"terms\":[]}."
)


def _extraction_prompt(
    text: str,
    context_rows: list[dict[str, Any]],
    model: str,
) -> str:
    lines = ["Utterance:", '"""', text, '"""']
    if context_rows:
        lines.append("Existing meanings for words present here:")
        for row in context_rows:
            definitions = row.get("definitions") or []
            if definitions:
                lines.append(f'- {row.get("term")}: ' + " | ".join(definitions))
        lines.append(
            "If an existing meaning still fits, repeat it. If this use changes or extends it, "
            "write the updated meaning."
        )
    lines.append(
        "Identify at most 8 terms actually present in the utterance that are worth tracking. "
        "A human or agent supplied these words; do not guess at their private beliefs."
    )
    return "\n".join(lines)
