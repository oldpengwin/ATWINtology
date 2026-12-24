"""SQLite storage: one portable file, WAL, explicit transactions, no magic."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from typing import Iterator

from .errors import StorageBusy, StorageError

LOG = logging.getLogger(__name__)
CURRENT_SCHEMA = 7
BEGIN_RETRIES = 3
BEGIN_BACKOFF_SECONDS = 0.05
BACKUP_MANIFEST_SUFFIX = ".manifest.json"
BACKUP_MANIFEST_FORMAT = 1


def backup_manifest_path(path: str | Path) -> Path:
    return Path(str(Path(path).expanduser()) + BACKUP_MANIFEST_SUFFIX)


def _file_digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def write_backup_manifest(path: str | Path, *, user_version: int) -> Path:
    """Write the content receipt a backup must carry to be trusted."""
    target = Path(path).expanduser()
    sha256, size = _file_digest(target)
    manifest = {
        "format": BACKUP_MANIFEST_FORMAT,
        "sha256": sha256,
        "bytes": size,
        "user_version": int(user_version),
    }
    manifest_path = backup_manifest_path(target)
    temporary = manifest_path.with_name(manifest_path.name + ".tmp")
    temporary.write_text(
        json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, manifest_path)
    return manifest_path


def verify_backup_manifest(path: str | Path) -> dict[str, object]:
    """Require the backup's content receipt and prove the file still matches it."""
    target = Path(path).expanduser()
    manifest_path = backup_manifest_path(target)
    if not manifest_path.is_file():
        raise StorageError(
            "backup manifest is missing",
            hint="Create the backup through the supported backup command so its receipt is written.",
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise StorageError("backup manifest is unreadable") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != BACKUP_MANIFEST_FORMAT:
        raise StorageError("backup manifest has an unsupported format")
    sha256, size = _file_digest(target)
    if manifest.get("sha256") != sha256 or manifest.get("bytes") != size:
        raise StorageError(
            "backup does not match its manifest",
            hint="The backup content changed after it was written; do not restore it.",
        )
    return manifest


def _schema_statements() -> Iterator[str]:
    sql = (files("atwintology") / "schema.sql").read_text(encoding="utf-8")
    buffer: list[str] = []
    for line in sql.splitlines(keepends=True):
        buffer.append(line)
        candidate = "".join(buffer)
        if sqlite3.complete_statement(candidate):
            statement = candidate.strip()
            if statement:
                yield statement
            buffer.clear()
    if "".join(buffer).strip():
        raise StorageError("Embedded schema is incomplete")


class Database:
    """Thread-local SQLite connections over one file.

    The service is the owner of the file. Every write runs in an immediate
    transaction so two writers cannot both read a stale epoch and then write
    contradictory rows. A read-only reader never takes a write lock.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._local = threading.local()
        self._conns: set[sqlite3.Connection] = set()
        self._conns_lock = threading.Lock()
        self.journal_mode: str = "unknown"

    def _open(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self.path),
                timeout=8.0,
                isolation_level=None,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            row = conn.execute("PRAGMA journal_mode=WAL").fetchone()
            mode = str(row[0]).lower() if row else "unknown"
            self.journal_mode = mode
            if mode != "wal":
                LOG.warning(
                    "SQLite journal_mode is %r instead of 'wal' for %s; concurrent writers may contend",
                    mode,
                    self.path,
                )
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=8000")
            with self._conns_lock:
                self._conns.add(conn)
            return conn
        except (OSError, sqlite3.Error) as exc:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            raise StorageError(
                "Could not open the lexicon database",
                hint="Check that the data directory is writable.",
            ) from exc

    def connection(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._open()
            self._local.conn = conn
        return conn

    def in_transaction(self) -> bool:
        return bool(getattr(self._local, "depth", 0))

    def close(self) -> None:
        with self._conns_lock:
            conns = list(self._conns)
            self._conns.clear()
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local.conn = None
        self._local.depth = 0

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Atomic write block. Nested calls participate in the outer block."""
        conn = self.connection()
        depth = getattr(self._local, "depth", 0)
        if depth:
            self._local.depth = depth + 1
            try:
                yield conn
            finally:
                self._local.depth = depth
            return
        self._begin(conn)
        self._local.depth = 1
        try:
            yield conn
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            finally:
                self._local.depth = 0
            raise
        else:
            try:
                conn.execute("COMMIT")
            except sqlite3.Error as exc:
                try:
                    conn.execute("ROLLBACK")
                finally:
                    self._local.depth = 0
                raise StorageError("Could not commit the transaction") from exc
            self._local.depth = 0

    @contextmanager
    def read_transaction(self) -> Iterator[sqlite3.Connection]:
        """Consistent read snapshot without taking the SQLite write lock."""
        conn = self.connection()
        depth = getattr(self._local, "depth", 0)
        if depth:
            yield conn
            return
        try:
            conn.execute("BEGIN DEFERRED")
        except sqlite3.Error as exc:
            raise StorageError("Could not begin the read transaction") from exc
        try:
            yield conn
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            finally:
                raise
        else:
            conn.execute("COMMIT")

    def _begin(self, conn: sqlite3.Connection) -> None:
        last: sqlite3.Error | None = None
        for attempt in range(BEGIN_RETRIES):
            try:
                conn.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower():
                    raise StorageError("Could not begin the transaction") from exc
                last = exc
                time.sleep(BEGIN_BACKOFF_SECONDS * (attempt + 1))
        raise StorageBusy(
            "The lexicon is being written by another process",
            hint="Retry the same request once the other writer has finished.",
        ) from last

    def initialize(self) -> None:
        conn = self.connection()
        try:
            row = conn.execute("PRAGMA journal_mode=WAL").fetchone()
            mode = str(row[0]).lower() if row else "unknown"
            self.journal_mode = mode
            if mode != "wal":
                LOG.warning(
                    "SQLite WAL mode could not be enabled (got %r) for %s",
                    mode,
                    self.path,
                )
            with self.transaction():
                version = int(conn.execute("PRAGMA user_version").fetchone()[0])
                if version == 0:
                    for statement in _schema_statements():
                        conn.execute(statement)
                    conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA}")
                    conn.execute(
                        "INSERT OR IGNORE INTO meta (key, value) VALUES ('mutation_epoch', '0')"
                    )
                elif version == 1:
                    self._migrate_v1_to_v2(conn)
                    self._migrate_v2_to_v3(conn)
                    self._migrate_v3_to_v4(conn)
                    self._migrate_v4_to_v5(conn)
                    self._migrate_v5_to_v6(conn)
                    self._migrate_v6_to_v7(conn)
                elif version == 2:
                    self._migrate_v2_to_v3(conn)
                    self._migrate_v3_to_v4(conn)
                    self._migrate_v4_to_v5(conn)
                    self._migrate_v5_to_v6(conn)
                    self._migrate_v6_to_v7(conn)
                elif version == 3:
                    self._migrate_v3_to_v4(conn)
                    self._migrate_v4_to_v5(conn)
                    self._migrate_v5_to_v6(conn)
                    self._migrate_v6_to_v7(conn)
                elif version == 4:
                    self._migrate_v4_to_v5(conn)
                    self._migrate_v5_to_v6(conn)
                    self._migrate_v6_to_v7(conn)
                elif version == 5:
                    self._migrate_v5_to_v6(conn)
                    self._migrate_v6_to_v7(conn)
                elif version == 6:
                    self._migrate_v6_to_v7(conn)
                elif version != CURRENT_SCHEMA:
                    raise StorageError(
                        f"Database schema {version} is not supported by this build",
                        hint=f"This build reads schema {CURRENT_SCHEMA}.",
                    )
        except sqlite3.Error as exc:
            raise StorageError("Could not initialize the lexicon database") from exc
        conn.execute("PRAGMA foreign_keys=ON")

    def _migrate_v1_to_v2(self, conn: sqlite3.Connection) -> None:
        conn.execute("ALTER TABLE observations ADD COLUMN inbox_id TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX idx_observations_inbox "
            "ON observations (inbox_id) WHERE inbox_id IS NOT NULL"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sense_vector_log ("
            "seq INTEGER PRIMARY KEY AUTOINCREMENT, sense_id INTEGER NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE inbox ("
            "id TEXT PRIMARY KEY, "
            "owner_id TEXT NOT NULL, "
            "lexicon_id TEXT NOT NULL, "
            "request_key TEXT, "
            "request_hash TEXT, "
            "payload TEXT NOT NULL, "
            "status TEXT NOT NULL DEFAULT 'pending' "
            "CHECK (status IN ('pending', 'processing', 'done', 'error')), "
            "created_at INTEGER NOT NULL, "
            "started_at INTEGER, "
            "finished_at INTEGER, "
            "attempts INTEGER NOT NULL DEFAULT 0, "
            "error TEXT)"
        )
        conn.execute("CREATE INDEX idx_inbox_status ON inbox (status, created_at)")
        conn.execute("CREATE INDEX idx_inbox_owner ON inbox (owner_id, created_at DESC)")
        conn.execute(
            "CREATE UNIQUE INDEX idx_inbox_request "
            "ON inbox (owner_id, request_key) WHERE request_key IS NOT NULL"
        )
        conn.execute("PRAGMA user_version = 2")

    def _migrate_v2_to_v3(self, conn: sqlite3.Connection) -> None:
        conn.execute("ALTER TABLE inbox ADD COLUMN available_at INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE inbox ADD COLUMN lease_token TEXT")
        conn.execute("PRAGMA user_version = 3")

    def _migrate_v3_to_v4(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            "CREATE TABLE language_events ("
            "seq INTEGER PRIMARY KEY AUTOINCREMENT, "
            "owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE, "
            "lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE, "
            "kind TEXT NOT NULL, term_id INTEGER, sense_id INTEGER, revision_id INTEGER, "
            "actor_kind TEXT, actor_model TEXT, actor_credential_id TEXT, "
            "payload TEXT NOT NULL DEFAULT '{}', created_at INTEGER NOT NULL)"
        )
        conn.execute(
            "CREATE INDEX idx_language_events_owner ON language_events (owner_id, seq)"
        )
        conn.execute(
            "CREATE TABLE language_acts ("
            "id TEXT PRIMARY KEY, "
            "owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE, "
            "event_seq INTEGER NOT NULL, "
            "from_lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE, "
            "from_credential_id TEXT, from_kind TEXT NOT NULL, from_model TEXT, "
            "to_owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE, "
            "to_model TEXT, to_client_id TEXT, term_id INTEGER NOT NULL, sense_id INTEGER, "
            "kind TEXT NOT NULL CHECK (kind IN ('propose','challenge','confirm','defer','clarify')), "
            "text TEXT, reply_to TEXT, request_key TEXT, created_at INTEGER NOT NULL)"
        )
        conn.execute(
            "CREATE INDEX idx_language_acts_owner ON language_acts (owner_id, created_at DESC)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX idx_language_acts_request "
            "ON language_acts (owner_id, from_credential_id, request_key) "
            "WHERE request_key IS NOT NULL"
        )
        conn.execute(
            "CREATE TABLE agent_cursors ("
            "credential_id TEXT NOT NULL, client_id TEXT NOT NULL, "
            "owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE, "
            "cursor_seq INTEGER NOT NULL DEFAULT 0, last_seen_at INTEGER NOT NULL, "
            "acked_at INTEGER, PRIMARY KEY (credential_id, client_id))"
        )
        conn.execute(
            "CREATE INDEX idx_agent_cursors_owner ON agent_cursors (owner_id, last_seen_at DESC)"
        )
        conn.execute(
            "CREATE INDEX idx_agent_cursors_credential ON agent_cursors (credential_id)"
        )
        conn.execute("PRAGMA user_version = 4")

    def _migrate_v4_to_v5(self, conn: sqlite3.Connection) -> None:
        """Add explicit approval and the one-hop sense mapping view.

        Human-lane definitions that already existed are grandfathered as
        approvals: they were the owner's own written meanings in the owner's
        own lane, and silently demoting them would change what agents were
        already reading. Agent and model proposals are not grandfathered.
        """
        existing = {
            str(row[1]) for row in conn.execute("PRAGMA table_info(senses)").fetchall()
        }
        if "approved_revision_id" not in existing:
            conn.execute(
                "ALTER TABLE senses ADD COLUMN approved_revision_id INTEGER "
                "REFERENCES sense_revisions(id) ON DELETE SET NULL"
            )
        if "approved_at" not in existing:
            conn.execute("ALTER TABLE senses ADD COLUMN approved_at INTEGER")
        if "approved_by" not in existing:
            conn.execute("ALTER TABLE senses ADD COLUMN approved_by TEXT")
        fresh_approvals = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'sense_approvals'"
            ).fetchone()
            is None
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sense_approvals ("
            "id INTEGER PRIMARY KEY, "
            "owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE, "
            "sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE, "
            "revision_id INTEGER REFERENCES sense_revisions(id) ON DELETE CASCADE, "
            "decision TEXT NOT NULL DEFAULT 'approve' "
            "CHECK (decision IN ('approve', 'withdraw')), "
            "approver TEXT NOT NULL, note TEXT, validation_digest TEXT, "
            "validation_triples INTEGER, created_at INTEGER NOT NULL, "
            "CHECK ((decision = 'approve' AND revision_id IS NOT NULL) "
            "OR (decision = 'withdraw' AND revision_id IS NULL)))"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_approvals_sense ON sense_approvals "
            "(owner_id, sense_id, id DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_approvals_owner ON sense_approvals "
            "(owner_id, created_at DESC)"
        )
        conn.execute(
            "CREATE VIEW IF NOT EXISTS v_sense_index AS "
            "SELECT s.id, s.term_id, s.current_revision_id, s.definition, s.source, "
            "s.model, s.confidence, s.usage_count, s.created_at, s.updated_at, "
            "s.first_seen, s.last_seen, s.approved_revision_id, s.approved_at, "
            "s.approved_by, t.norm AS term_norm, t.display AS term_display, "
            "t.stem AS term_stem, t.lexicon_id AS lexicon_id, "
            "l.kind AS lexicon_kind, l.model AS lexicon_model, "
            "l.label AS lexicon_label "
            "FROM senses s JOIN terms t ON t.id = s.term_id "
            "JOIN lexicons l ON l.id = t.lexicon_id"
        )
        now = int(time.time() * 1000)
        rows = (
            conn.execute(
                "SELECT s.id AS sense_id, s.current_revision_id AS revision_id, "
                "l.owner_id AS owner_id "
                "FROM senses s JOIN sense_revisions r ON r.id = s.current_revision_id "
                "JOIN terms t ON t.id = s.term_id JOIN lexicons l ON l.id = t.lexicon_id "
                "WHERE l.kind = 'human' AND TRIM(s.definition) <> ''"
            ).fetchall()
            if fresh_approvals
            else []
        )
        for row in rows:
            conn.execute(
                "INSERT INTO sense_approvals "
                "(owner_id, sense_id, revision_id, decision, approver, note, created_at) "
                "VALUES (?, ?, ?, 'approve', 'migration', ?, ?)",
                (
                    row["owner_id"],
                    row["sense_id"],
                    row["revision_id"],
                    "Grandfathered from the human lane when approval became explicit.",
                    now,
                ),
            )
            conn.execute(
                "UPDATE senses SET approved_revision_id = ?, approved_at = ?, "
                "approved_by = 'migration' WHERE id = ?",
                (row["revision_id"], now, row["sense_id"]),
            )
        conn.execute("PRAGMA user_version = 5")

    def _migrate_v5_to_v6(self, conn: sqlite3.Connection) -> None:
        """Add the taxonomy graph and the handoff checkpoint table."""
        conn.execute(
            "CREATE TABLE IF NOT EXISTS taxonomy_classes ("
            "id INTEGER PRIMARY KEY, "
            "owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE, "
            "name TEXT NOT NULL, norm TEXT NOT NULL, "
            "parent_id INTEGER REFERENCES taxonomy_classes(id) ON DELETE SET NULL, "
            "description TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, "
            "UNIQUE (owner_id, norm))"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_taxonomy_classes_owner "
            "ON taxonomy_classes (owner_id, id)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sense_classes ("
            "sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE, "
            "class_id INTEGER NOT NULL REFERENCES taxonomy_classes(id) ON DELETE CASCADE, "
            "source TEXT, confidence REAL NOT NULL DEFAULT 1.0 "
            "CHECK (confidence BETWEEN 0 AND 1), created_at INTEGER NOT NULL, "
            "PRIMARY KEY (sense_id, class_id)) WITHOUT ROWID"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sense_classes_class "
            "ON sense_classes (class_id)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS handoffs ("
            "id INTEGER PRIMARY KEY, "
            "owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE, "
            "lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE, "
            "credential_id TEXT, client_id TEXT, actor_kind TEXT, actor_model TEXT, "
            "state TEXT NOT NULL, state_digest TEXT NOT NULL, state_bytes INTEGER NOT NULL, "
            "cursor_seq INTEGER NOT NULL, note TEXT, created_at INTEGER NOT NULL)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_handoffs_owner ON handoffs (owner_id, id DESC)"
        )
        conn.execute("PRAGMA user_version = 6")

    def _migrate_v6_to_v7(self, conn: sqlite3.Connection) -> None:
        """Add the term-contention cooldown and its lookup index."""
        conn.execute(
            "CREATE TABLE IF NOT EXISTS term_contentions ("
            "owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE, "
            "term_norm TEXT NOT NULL, locked_until INTEGER, "
            "incident_count INTEGER NOT NULL DEFAULT 0, last_incident_at INTEGER, "
            "last_cleared_at INTEGER, last_actor_kind TEXT, last_actor_model TEXT, "
            "updated_at INTEGER NOT NULL, "
            "PRIMARY KEY (owner_id, term_norm)) WITHOUT ROWID"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_language_events_term_time "
            "ON language_events (owner_id, term_id, created_at)"
        )
        conn.execute("PRAGMA user_version = 7")

    # -- small metadata helpers -------------------------------------------------

    def meta_get(self, key: str, default: str | None = None) -> str | None:
        row = self.connection().execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ).fetchone()
        return str(row["value"]) if row is not None else default

    def meta_set(self, key: str, value: str) -> None:
        self.connection().execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def mutation_epoch(self) -> int:
        return int(self.meta_get("mutation_epoch", "0") or "0")

    def bump_epoch(self) -> int:
        row = self.connection().execute(
            "INSERT INTO meta (key, value) VALUES ('mutation_epoch', '1') "
            "ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT) "
            "RETURNING CAST(value AS INTEGER)"
        ).fetchone()
        return int(row[0]) if row is not None else 1

    def backup(self, destination: str | Path) -> Path:
        if self.in_transaction():
            raise StorageError(
                "Cannot back up the database while a transaction is open",
                hint="Finish the active transaction before calling backup().",
            )
        target_path = Path(destination).expanduser()
        if not self.path.is_file():
            raise StorageError(
                "Cannot back up: the database file does not exist",
                hint="Initialize the store or check ATWINTOLOGY_HOME before backing it up.",
            )
        if target_path.resolve() == self.path.resolve():
            raise StorageError(
                "Cannot back up the database onto itself",
                hint="Choose a destination path outside the source database.",
            )
        for suffix in ("-wal", "-shm", "-journal"):
            if Path(str(target_path) + suffix).exists():
                raise StorageError(
                    "Cannot overwrite a backup with SQLite sidecar files present",
                    hint="Choose a clean destination path or remove the stale sidecars first.",
                )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        source = None
        target = None
        version = 0
        descriptor, staging_name = tempfile.mkstemp(
            prefix=f".{target_path.name}.", suffix=".tmp", dir=str(target_path.parent)
        )
        os.close(descriptor)
        staging = Path(staging_name)
        try:
            source = sqlite3.connect(str(self.path), timeout=8.0)
            version = int(source.execute("PRAGMA user_version").fetchone()[0])
            if not 1 <= version <= CURRENT_SCHEMA:
                raise StorageError(
                    "Cannot back up an uninitialized or unsupported database",
                    hint="Initialize the store before backing it up.",
                )
            target = sqlite3.connect(str(staging))
            source.backup(target)
        except sqlite3.Error as exc:
            if staging.exists():
                staging.unlink()
            raise StorageError("Could not write the database backup") from exc
        except BaseException:
            if staging.exists():
                staging.unlink()
            raise
        finally:
            if target is not None:
                target.close()
            if source is not None:
                source.close()
        try:
            os.replace(staging, target_path)
            write_backup_manifest(target_path, user_version=version)
        finally:
            if staging.exists():
                staging.unlink()
        return target_path
