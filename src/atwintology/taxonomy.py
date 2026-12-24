"""Owner-scoped taxonomy classes and their assignments to senses."""

from __future__ import annotations

import sqlite3
from typing import Any, Iterable

from .errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from .lexicon import (
    Principal,
    _check_definition_source,
    _ensure_credential_active,
    _validate_owner,
)
from .timeutil import now_ms
from .tokenize import normalize_surface, normalize_term


def _chunks(values: Iterable[int], size: int = 400) -> Iterable[list[int]]:
    batch: list[int] = []
    for value in values:
        batch.append(value)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _placeholders(count: int) -> str:
    return ",".join("?" for _ in range(count))


def _confidence(value: Any) -> float:
    if value is None:
        return 1.0
    if isinstance(value, bool):
        raise ValidationError("confidence must be a number between 0 and 1")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("confidence must be a number between 0 and 1") from exc
    if not 0.0 <= number <= 1.0:
        raise ValidationError("confidence must be a number between 0 and 1")
    return number


class TaxonomyService:
    """Writes classes and sense assignments; reads are owner-scoped."""

    def __init__(self, service: Any, retrieval: Any) -> None:
        self.service = service
        self.retrieval = retrieval
        self.db = service.db

    def _owner(self, owner: Any, principal: Principal | None) -> str:
        owner_id = _validate_owner(owner)
        if principal is not None and not principal.is_master and principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        return owner_id

    def _class_payload(
        self, conn: sqlite3.Connection, row: sqlite3.Row, by_id: dict[int, sqlite3.Row]
    ) -> dict[str, Any]:
        path: list[str] = []
        current: sqlite3.Row | None = row
        seen: set[int] = set()
        while current is not None:
            class_id = int(current["id"])
            if class_id in seen:
                break
            seen.add(class_id)
            path.append(str(current["name"]))
            parent_id = current["parent_id"]
            current = by_id.get(int(parent_id)) if parent_id is not None else None
        path.reverse()
        return {
            "id": int(row["id"]),
            "owner_id": str(row["owner_id"]),
            "name": str(row["name"]),
            "norm": str(row["norm"]),
            "parent_id": int(row["parent_id"]) if row["parent_id"] is not None else None,
            "description": row["description"],
            "path": path,
            "created_at": int(row["created_at"]),
            "updated_at": int(row["updated_at"]),
        }

    def list_classes(
        self, owner: Any, *, principal: Principal | None = None
    ) -> dict[str, Any]:
        owner_id = self._owner(owner, principal)
        conn = self.db.connection()
        rows = conn.execute(
            "SELECT id, owner_id, name, norm, parent_id, description, created_at, updated_at "
            "FROM taxonomy_classes WHERE owner_id = ? ORDER BY name COLLATE NOCASE, id",
            (owner_id,),
        ).fetchall()
        by_id = {int(row["id"]): row for row in rows}
        return {
            "owner_id": owner_id,
            "classes": [self._class_payload(conn, row, by_id) for row in rows],
        }

    def _find_class(
        self, conn: sqlite3.Connection, owner_id: str, reference: Any
    ) -> sqlite3.Row | None:
        if isinstance(reference, bool):
            raise ValidationError("class must be an id or a name")
        if isinstance(reference, int) or (
            isinstance(reference, str) and reference.strip().isdigit()
        ):
            try:
                class_id = int(reference)
            except (TypeError, ValueError) as exc:
                raise ValidationError("class must be an id or a name") from exc
            return conn.execute(
                "SELECT * FROM taxonomy_classes WHERE owner_id = ? AND id = ?",
                (owner_id, class_id),
            ).fetchone()
        if not isinstance(reference, str) or not reference.strip():
            raise ValidationError("class is required")
        try:
            norm = normalize_term(reference)
        except ValueError as exc:
            raise ValidationError(f"invalid class name: {exc}") from exc
        return conn.execute(
            "SELECT * FROM taxonomy_classes WHERE owner_id = ? AND norm = ?",
            (owner_id, norm),
        ).fetchone()

    def create_class(
        self,
        owner: Any,
        name: Any,
        *,
        parent: Any = None,
        description: Any = None,
        principal: Principal | None = None,
        client_id: Any = None,
    ) -> dict[str, Any]:
        owner_id = self._owner(owner, principal)
        try:
            norm = normalize_term(name)
        except ValueError as exc:
            raise ValidationError(f"invalid class name: {exc}") from exc
        display = normalize_surface(str(name))
        if not display:
            raise ValidationError("class name is required")
        description_text = str(description).strip() if description is not None else None
        if description_text and len(description_text) > 500:
            raise ValidationError("class description is longer than 500 characters")
        actor = self.service._language_actor(principal)
        self._gate(owner_id, principal, client_id)
        now = now_ms()
        with self.db.transaction():
            conn = self.db.connection()
            _ensure_credential_active(conn, principal)
            self.service._ensure_owner(conn, owner_id, None)
            parent_id: int | None = None
            if parent is not None and str(parent).strip():
                parent_row = self._find_class(conn, owner_id, parent)
                if parent_row is None:
                    raise NotFoundError("Parent class not found")
                parent_id = int(parent_row["id"])
            try:
                cursor = conn.execute(
                    "INSERT INTO taxonomy_classes "
                    "(owner_id, name, norm, parent_id, description, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (owner_id, display, norm, parent_id, description_text, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError("That class already exists") from exc
            class_id = int(cursor.lastrowid)
            event_lexicon = self._event_lexicon(conn, owner_id, actor)
            self.service._emit_language_event(
                conn,
                event_lexicon,
                "taxonomy.class.created",
                payload={
                    "class_id": class_id,
                    "name": display,
                    "parent_id": parent_id,
                },
                now=now,
                actor_kind=actor["kind"],
                actor_model=actor["model"],
                actor_credential_id=actor["credential_id"],
            )
            self.service.db.bump_epoch()
            rows = conn.execute(
                "SELECT * FROM taxonomy_classes WHERE owner_id = ?", (owner_id,)
            ).fetchall()
            by_id = {int(row["id"]): row for row in rows}
            row = by_id[class_id]
            payload = self._class_payload(conn, row, by_id)
            payload["owner_id"] = owner_id
            return payload

    def delete_class(
        self,
        owner: Any,
        class_id: Any,
        *,
        principal: Principal | None = None,
        client_id: Any = None,
    ) -> dict[str, Any]:
        owner_id = self._owner(owner, principal)
        try:
            class_id = int(class_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError("class_id must be an integer") from exc
        actor = self.service._language_actor(principal)
        self._gate(owner_id, principal, client_id)
        with self.db.transaction():
            conn = self.db.connection()
            _ensure_credential_active(conn, principal)
            row = conn.execute(
                "SELECT id, name FROM taxonomy_classes WHERE owner_id = ? AND id = ?",
                (owner_id, class_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Class not found")
            conn.execute(
                "DELETE FROM taxonomy_classes WHERE owner_id = ? AND id = ?",
                (owner_id, class_id),
            )
            event_lexicon = self._event_lexicon(conn, owner_id, actor)
            self.service._emit_language_event(
                conn,
                event_lexicon,
                "taxonomy.class.deleted",
                payload={"class_id": class_id, "name": str(row["name"])},
                now=now_ms(),
                actor_kind=actor["kind"],
                actor_model=actor["model"],
                actor_credential_id=actor["credential_id"],
            )
            self.service.db.bump_epoch()
        return {"owner_id": owner_id, "class_id": class_id, "deleted": True}

    def _gate(
        self, owner_id: str, principal: Principal | None, client_id: Any
    ) -> None:
        self.service.require_agent_sync(
            owner=owner_id, principal=principal, client_id=client_id
        )

    def _event_lexicon(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        actor: dict[str, Any],
    ) -> str:
        if actor["kind"] == "agent":
            return self.service._ensure_lexicon(
                conn, owner_id, "agent", actor["model"]
            )
        return self.service._ensure_lexicon(conn, owner_id, "human", None)

    def _writable_sense(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        sense_id: int,
        principal: Principal | None,
    ) -> sqlite3.Row:
        row = conn.execute(
            "SELECT s.id, s.term_id, t.display AS term, l.id AS lexicon_id, l.owner_id, l.kind, l.model "
            "FROM senses s JOIN terms t ON t.id = s.term_id "
            "JOIN lexicons l ON l.id = t.lexicon_id WHERE s.id = ?",
            (sense_id,),
        ).fetchone()
        if row is None or str(row["owner_id"]) != owner_id:
            raise NotFoundError("Sense not found")
        if principal is None or principal.is_master:
            return row
        if principal.owner_id != owner_id:
            raise ForbiddenError("This credential belongs to another owner")
        kind = str(row["kind"])
        if principal.kind == "agent":
            if kind != "agent" or str(row["model"] or "") != str(principal.model or ""):
                raise ForbiddenError("An agent credential cannot classify another lane")
        elif principal.kind == "human" and kind != "human":
            raise ForbiddenError("A human credential cannot classify an agent lane")
        return row

    def assign_sense(
        self,
        owner: Any,
        sense_id: Any,
        class_ref: Any,
        *,
        principal: Principal | None = None,
        source: str | None = None,
        confidence: Any = None,
        client_id: Any = None,
    ) -> dict[str, Any]:
        owner_id = self._owner(owner, principal)
        try:
            sense_value = int(sense_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError("sense_id must be an integer") from exc
        confidence_value = _confidence(confidence)
        if source is None:
            source_value = (
                "agent" if principal is not None and principal.kind == "agent" else "manual"
            )
        else:
            source_value = str(source).strip().lower()
            if source_value not in {"manual", "agent", "import"}:
                raise ValidationError("source must be manual, agent, or import")
        _check_definition_source(principal, source_value)
        actor = self.service._language_actor(principal)
        self._gate(owner_id, principal, client_id)
        now = now_ms()
        with self.db.transaction():
            conn = self.db.connection()
            _ensure_credential_active(conn, principal)
            sense_row = self._writable_sense(conn, owner_id, sense_value, principal)
            class_row = self._find_class(conn, owner_id, class_ref)
            if class_row is None:
                raise NotFoundError("Class not found")
            class_id = int(class_row["id"])
            conn.execute(
                "INSERT INTO sense_classes "
                "(sense_id, class_id, source, confidence, created_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(sense_id, class_id) DO UPDATE SET "
                "source = excluded.source, confidence = excluded.confidence",
                (sense_value, class_id, source_value, confidence_value, now),
            )
            self.service._emit_language_event(
                conn,
                str(sense_row["lexicon_id"]),
                "taxonomy.assigned",
                term_id=int(sense_row["term_id"]),
                sense_id=sense_value,
                payload={
                    "sense_id": sense_value,
                    "term_id": int(sense_row["term_id"]),
                    "term": str(sense_row["term"]),
                    "class_id": class_id,
                    "class": str(class_row["name"]),
                    "source": source_value,
                    "confidence": confidence_value,
                },
                now=now,
                actor_kind=actor["kind"],
                actor_model=actor["model"],
                actor_credential_id=actor["credential_id"],
            )
            self.db.bump_epoch()
        return {
            "owner_id": owner_id,
            "sense_id": sense_value,
            "class_id": class_id,
            "class": str(class_row["name"]),
            "source": source_value,
            "confidence": confidence_value,
        }

    def assign_term(
        self,
        owner: Any,
        term: Any,
        class_ref: Any,
        *,
        scope: str = "human",
        model: str | None = None,
        sense_id: int | None = None,
        principal: Principal | None = None,
        source: str | None = None,
        confidence: Any = None,
        client_id: Any = None,
    ) -> dict[str, Any]:
        owner_id = self._owner(owner, principal)
        self.service.resolve_view(owner_id, scope, model, principal=principal)
        if sense_id is None:
            detail = self.retrieval.detail(
                owner_id, scope=scope, model=model, term=term
            )
            senses = detail.get("senses") or []
            if not senses:
                raise NotFoundError("That term has no sense to classify")
            sense_id = int(senses[0]["id"])
        return self.assign_sense(
            owner_id,
            sense_id,
            class_ref,
            principal=principal,
            source=source,
            confidence=confidence,
            client_id=client_id,
        )

    def unassign_sense(
        self,
        owner: Any,
        sense_id: Any,
        class_ref: Any,
        *,
        principal: Principal | None = None,
        client_id: Any = None,
    ) -> dict[str, Any]:
        owner_id = self._owner(owner, principal)
        try:
            sense_value = int(sense_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError("sense_id must be an integer") from exc
        actor = self.service._language_actor(principal)
        self._gate(owner_id, principal, client_id)
        with self.db.transaction():
            conn = self.db.connection()
            _ensure_credential_active(conn, principal)
            sense_row = self._writable_sense(conn, owner_id, sense_value, principal)
            class_row = self._find_class(conn, owner_id, class_ref)
            if class_row is None:
                raise NotFoundError("Class not found")
            class_id = int(class_row["id"])
            conn.execute(
                "DELETE FROM sense_classes WHERE sense_id = ? AND class_id = ?",
                (sense_value, class_id),
            )
            self.service._emit_language_event(
                conn,
                str(sense_row["lexicon_id"]),
                "taxonomy.unassigned",
                term_id=int(sense_row["term_id"]),
                sense_id=sense_value,
                payload={
                    "sense_id": sense_value,
                    "term_id": int(sense_row["term_id"]),
                    "term": str(sense_row["term"]),
                    "class_id": class_id,
                    "class": str(class_row["name"]),
                },
                now=now_ms(),
                actor_kind=actor["kind"],
                actor_model=actor["model"],
                actor_credential_id=actor["credential_id"],
            )
            self.db.bump_epoch()
        return {
            "owner_id": owner_id,
            "sense_id": sense_value,
            "class_id": class_id,
            "class": str(class_row["name"]),
            "removed": True,
        }


def sense_class_ids(
    conn: sqlite3.Connection, sense_ids: Iterable[int]
) -> dict[int, list[int]]:
    """Return the direct class ids for each sense id."""
    result: dict[int, list[int]] = {}
    values = [int(value) for value in sense_ids]
    for chunk in _chunks(values):
        rows = conn.execute(
            "SELECT sense_id, class_id FROM sense_classes WHERE sense_id IN ("
            + _placeholders(len(chunk)) + ") ORDER BY class_id",
            chunk,
        ).fetchall()
        for row in rows:
            result.setdefault(int(row["sense_id"]), []).append(int(row["class_id"]))
    return result


def taxonomy_overlay(
    conn: sqlite3.Connection, owner_id: str, term_to_node: dict[int, str]
) -> dict[str, Any]:
    """Return the classes used by a grid view and the class ids per node."""
    if not term_to_node:
        return {"classes": [], "by_node": {}}
    classes = conn.execute(
        "SELECT id, owner_id, name, norm, parent_id, description, created_at, updated_at "
        "FROM taxonomy_classes WHERE owner_id = ? ORDER BY name COLLATE NOCASE, id",
        (owner_id,),
    ).fetchall()
    if not classes:
        return {"classes": [], "by_node": {}}
    by_id = {int(row["id"]): row for row in classes}
    used: set[int] = set()
    by_node: dict[str, set[int]] = {}
    term_ids = list(term_to_node)
    for chunk in _chunks(term_ids):
        found = conn.execute(
            "SELECT s.term_id, sc.class_id FROM sense_classes sc "
            "JOIN senses s ON s.id = sc.sense_id "
            "JOIN taxonomy_classes c ON c.id = sc.class_id "
            "WHERE c.owner_id = ? AND s.term_id IN (" + _placeholders(len(chunk)) + ")",
            (owner_id, *chunk),
        ).fetchall()
        for row in found:
            class_id = int(row["class_id"])
            used.add(class_id)
            node_id = term_to_node[int(row["term_id"])]
            by_node.setdefault(node_id, set()).add(class_id)
    # A class with only descendants still belongs on the plate as an ancestor.
    for class_id in list(used):
        ancestor_row = by_id.get(class_id)
        while ancestor_row is not None and ancestor_row["parent_id"] is not None:
            parent_id = int(ancestor_row["parent_id"])
            used.add(parent_id)
            ancestor_row = by_id.get(parent_id)
    payload = []
    for class_id in sorted(used):
        row = by_id.get(class_id)
        if row is None:
            continue
        path: list[str] = []
        current: sqlite3.Row | None = row
        seen: set[int] = set()
        while current is not None:
            current_id = int(current["id"])
            if current_id in seen:
                break
            seen.add(current_id)
            path.append(str(current["name"]))
            parent_id = current["parent_id"]
            current = by_id.get(int(parent_id)) if parent_id is not None else None
        path.reverse()
        payload.append(
            {
                "id": int(row["id"]),
                "owner_id": owner_id,
                "name": str(row["name"]),
                "norm": str(row["norm"]),
                "parent_id": int(row["parent_id"]) if row["parent_id"] is not None else None,
                "description": row["description"],
                "path": path,
                "created_at": int(row["created_at"]),
                "updated_at": int(row["updated_at"]),
            }
        )
    return {
        "classes": payload,
        "by_node": {node: sorted(class_ids) for node, class_ids in by_node.items()},
    }
