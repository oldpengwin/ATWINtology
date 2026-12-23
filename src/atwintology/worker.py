"""Durable write-behind worker for the local inbox."""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
import threading
from typing import Any

from .errors import (
    AtwintologyError,
    ForbiddenError,
    ProviderUnavailable,
    StorageBusy,
)
from .lexicon import LexiconService, Principal
from .timeutil import now_ms
from .tokenize import content_tokens

LOG = logging.getLogger(__name__)
MAX_WORKER_ATTEMPTS = 5


def _is_transient(error: AtwintologyError) -> bool:
    return isinstance(error, (StorageBusy, ProviderUnavailable)) or error.status in {
        502,
        503,
    }


class LexiconWorker:
    """Claim inbox rows, ingest them, and record a terminal state.

    The queue is in the same SQLite file as the lexicon. Claims are committed
    before model calls, so a slow embedding or extraction never holds a write
    transaction. Stale ``processing`` rows are returned to ``pending`` after a
    lease; the observation's unique ``inbox_id`` makes the replay idempotent.
    """

    def __init__(
        self,
        service: LexiconService,
        *,
        batch_size: int = 64,
        poll_seconds: float = 0.25,
        lease_seconds: int = 300,
    ) -> None:
        self.service = service
        self.batch_size = max(1, min(int(batch_size), 500))
        self.poll_seconds = max(0.05, min(float(poll_seconds), 60.0))
        self.lease_seconds = max(30, min(int(lease_seconds), 3600))

    def _claim(self) -> tuple[list[sqlite3.Row], str]:
        now = now_ms()
        stale_before = now - self.lease_seconds * 1000
        lease_token = f"lease_{secrets.token_hex(8)}"
        lease_exhausted_payload = json.dumps(
            {
                "code": "lease_exhausted",
                "message": "The background item exceeded the maximum lease-loss retries.",
                "hint": "Inspect the worker log and requeue errors if needed.",
            },
            ensure_ascii=False,
        )
        with self.service.db.transaction():
            conn = self.service.db.connection()
            # Fail items that repeatedly lost their lease instead of ping-ponging forever.
            conn.execute(
                "UPDATE inbox SET status = 'error', finished_at = ?, lease_token = NULL, "
                "error = ? WHERE status = 'processing' AND started_at IS NOT NULL "
                "AND started_at < ? AND attempts >= ?",
                (now, lease_exhausted_payload, stale_before, MAX_WORKER_ATTEMPTS),
            )
            conn.execute(
                "UPDATE inbox SET status = 'pending', started_at = NULL, "
                "lease_token = NULL, available_at = 0 "
                "WHERE status = 'processing' AND started_at IS NOT NULL AND started_at < ?",
                (stale_before,),
            )
            candidates = conn.execute(
                "SELECT id FROM inbox "
                "WHERE status = 'pending' AND available_at <= ? "
                "ORDER BY created_at, id LIMIT ?",
                (now, self.batch_size),
            ).fetchall()
            if not candidates:
                return [], lease_token
            conn.executemany(
                "UPDATE inbox SET status = 'processing', started_at = ?, "
                "lease_token = ?, attempts = attempts + 1 "
                "WHERE id = ? AND status = 'pending'",
                [(now, lease_token, str(row["id"])) for row in candidates],
            )
            # Re-select strictly by lease_token so two workers never process the same row.
            claimed = conn.execute(
                "SELECT id, payload, attempts FROM inbox "
                "WHERE lease_token = ? AND status = 'processing' "
                "ORDER BY created_at, id",
                (lease_token,),
            ).fetchall()
        return list(claimed), lease_token

    def _queued_credential_active(self, payload: dict[str, Any]) -> bool:
        principal = payload.get("principal")
        if not isinstance(principal, dict):
            return True
        credential_id = principal.get("credential_id")
        if not credential_id:
            return True
        if str(principal.get("kind") or "") == "master":
            return True
        credential = self.service.db.connection().execute(
            "SELECT revoked_at FROM credentials WHERE id = ?",
            (credential_id,),
        ).fetchone()
        return credential is not None and credential["revoked_at"] is None

    def _prewarm(self, rows: list[sqlite3.Row]) -> None:
        """Batch the model calls the individual ingests are about to make.

        Contexts, explicit definition texts, and candidate surface texts are
        embedded once per kind for the chunk. The ingest path then finds them in
        the provider's memory cache instead of making one call per item. A
        failure here is left to the per-item retry path.
        """
        contexts: list[str] = []
        surfaces: set[str] = set()
        definitions: set[str] = set()
        for row in rows:
            try:
                payload = json.loads(str(row["payload"]))
            except (TypeError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            if not self._queued_credential_active(payload):
                continue
            text = payload.get("text")
            if isinstance(text, str):
                contexts.append(text)
                for token in content_tokens(text):
                    surfaces.add(token.surface)
            for definition in payload.get("definitions") or []:
                if isinstance(definition, dict) and isinstance(
                    definition.get("definition"), str
                ):
                    definitions.add(definition["definition"])
        try:
            if contexts:
                self.service.models.embed(
                    list(dict.fromkeys(contexts)), kind="context"
                )
            if definitions:
                self.service.models.embed(sorted(definitions), kind="definition")
            if surfaces:
                self.service.models.embed(sorted(surfaces), kind="surface")
        except Exception:
            LOG.exception("worker prewarm failed; individual items will retry")

    def _heartbeat(self, lease_token: str) -> None:
        with self.service.db.transaction():
            self.service.db.connection().execute(
                "UPDATE inbox SET started_at = ? "
                "WHERE status = 'processing' AND lease_token = ?",
                (now_ms(), lease_token),
            )

    def _finish(self, inbox_id: str, lease_token: str) -> bool:
        now = now_ms()
        with self.service.db.transaction():
            cursor = self.service.db.connection().execute(
                "UPDATE inbox SET status = 'done', finished_at = ?, lease_token = NULL, "
                "error = NULL WHERE id = ? AND status = 'processing' AND lease_token = ?",
                (now, inbox_id, lease_token),
            )
            return bool(cursor.rowcount)

    def _fail(
        self,
        inbox_id: str,
        lease_token: str,
        attempts: int,
        error: Any,
    ) -> bool:
        now = now_ms()
        payload = (
            error.public()
            if isinstance(error, AtwintologyError)
            else {
                "code": "internal_error",
                "message": "The background item failed.",
                "hint": "Inspect the worker log and retry the item.",
            }
        )
        transient = (
            (isinstance(error, AtwintologyError) and _is_transient(error))
            or not isinstance(error, AtwintologyError)
        )
        if transient and attempts < MAX_WORKER_ATTEMPTS:
            delay_ms = int(min(60.0, 0.5 * (2 ** max(0, attempts - 1))) * 1000)
            with self.service.db.transaction():
                cursor = self.service.db.connection().execute(
                    "UPDATE inbox SET status = 'pending', started_at = NULL, "
                    "lease_token = NULL, available_at = ?, finished_at = NULL, error = ? "
                    "WHERE id = ? AND status = 'processing' AND lease_token = ?",
                    (now + delay_ms, json.dumps(payload, ensure_ascii=False), inbox_id, lease_token),
                )
            return bool(cursor.rowcount)
        with self.service.db.transaction():
            self.service.db.connection().execute(
                "UPDATE inbox SET status = 'error', finished_at = ?, lease_token = NULL, "
                "error = ? WHERE id = ? AND status = 'processing' AND lease_token = ?",
                (now, json.dumps(payload, ensure_ascii=False), inbox_id, lease_token),
            )
        return False

    def requeue_errors(self, *, limit: int = 200) -> int:
        with self.service.db.transaction():
            conn = self.service.db.connection()
            rows = conn.execute(
                "SELECT id FROM inbox WHERE status = 'error' ORDER BY created_at, id LIMIT ?",
                (max(1, min(int(limit), 1000)),),
            ).fetchall()
            ids = [str(row["id"]) for row in rows]
            if ids:
                marks = ",".join("?" for _ in ids)
                conn.execute(
                    f"UPDATE inbox SET status = 'pending', started_at = NULL, "
                    f"finished_at = NULL, lease_token = NULL, available_at = 0, "
                    f"attempts = 0, error = NULL WHERE id IN ({marks})",
                    ids,
                )
            return len(ids)

    def run_once(self) -> dict[str, Any]:
        rows, lease_token = self._claim()
        summary = {
            "claimed": len(rows),
            "done": 0,
            "errors": 0,
            "duplicates": 0,
            "retries": 0,
            "lost": 0,
        }
        for start in range(0, len(rows), 64):
            chunk = rows[start:start + 64]
            self._prewarm(chunk)
            with self.service.db.transaction():
                conn = self.service.db.connection()
                for idx, row in enumerate(chunk):
                    inbox_id = str(row["id"])
                    attempts = int(row["attempts"])
                    sp = f"sp_inbox_{idx}"
                    conn.execute(f"SAVEPOINT {sp}")
                    try:
                        payload = json.loads(str(row["payload"]))
                        if not isinstance(payload, dict):
                            raise ValueError("inbox payload is not an object")
                        principal_data = payload.pop("principal", None)
                        principal = None
                        if principal_data is not None:
                            principal = Principal(
                                kind=str(principal_data.get("kind") or "human"),
                                owner_id=principal_data.get("owner_id"),
                                model=principal_data.get("model"),
                                credential_id=principal_data.get("credential_id"),
                            )
                        if (
                            principal is not None
                            and principal.credential_id
                            and not principal.is_master
                        ):
                            credential = conn.execute(
                                "SELECT revoked_at FROM credentials WHERE id = ?",
                                (principal.credential_id,),
                            ).fetchone()
                            if credential is None or credential["revoked_at"] is not None:
                                raise ForbiddenError(
                                    "The credential for this queued item was revoked before processing"
                                )
                        result = self.service.ingest(
                            **payload,
                            inbox_id=inbox_id,
                            principal=principal,
                        )
                    except AtwintologyError as error:
                        conn.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                        conn.execute(f"RELEASE SAVEPOINT {sp}")
                        if self._fail(inbox_id, lease_token, attempts, error):
                            summary["retries"] += 1
                        else:
                            summary["errors"] += 1
                    except Exception:
                        conn.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                        conn.execute(f"RELEASE SAVEPOINT {sp}")
                        LOG.exception("inbox item %s failed", inbox_id)
                        if self._fail(inbox_id, lease_token, attempts, None):
                            summary["retries"] += 1
                        else:
                            summary["errors"] += 1
                    else:
                        conn.execute(f"RELEASE SAVEPOINT {sp}")
                        duplicate = bool(result.get("duplicate"))
                        if self._finish(inbox_id, lease_token):
                            summary["done"] += 1
                            if duplicate:
                                summary["duplicates"] += 1
                        else:
                            summary["lost"] += 1
                self._heartbeat(lease_token)
        return summary

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        stop = stop_event or threading.Event()
        while not stop.is_set():
            try:
                result = self.run_once()
            except Exception:
                LOG.exception("worker poll failed")
                stop.wait(self.poll_seconds)
                continue
            if result["claimed"] == 0:
                stop.wait(self.poll_seconds)


def process_inbox_once(
    service: LexiconService,
    *,
    batch_size: int = 64,
    lease_seconds: int = 300,
) -> dict[str, Any]:
    return LexiconWorker(
        service,
        batch_size=batch_size,
        lease_seconds=lease_seconds,
    ).run_once()
