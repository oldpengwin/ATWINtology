#!/usr/bin/env python3
"""Prove that an ATWINtology backup can be created, restored, and trusted.

The drill seeds an isolated store, takes a real SQLite online backup, restores
it into a fresh home, and checks integrity and content. It also proves that a
missing or corrupt backup is refused instead of silently becoming an empty
store. Standard output is always one machine-readable JSON object.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from atwintology.app import Runtime, build_runtime  # noqa: E402
from atwintology.config import load_config  # noqa: E402
from atwintology.db import (  # noqa: E402
    CURRENT_SCHEMA,
    Database,
    _file_digest,
    verify_backup_manifest,
)
from atwintology.errors import StorageError  # noqa: E402

TABLES = (
    "owners",
    "lexicons",
    "terms",
    "senses",
    "observations",
    "occurrences",
    "credentials",
    "language_events",
    "language_acts",
    "agent_cursors",
    "clarifications",
    "embedding_cache",
    "inbox",
    "meta",
    "sense_approvals",
    "sense_fts",
    "sense_relations",
    "sense_revisions",
    "sense_vector_log",
    "term_minutes",
    "term_stats",
    "term_surfaces",
)


class BackupDrillError(RuntimeError):
    """A backup cannot be trusted as a restore source."""


def _file_bytes(path: Path) -> bytes:
    content = path.read_bytes()
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.is_file():
            content += sidecar.read_bytes()
    return content


def _runtime(home: Path) -> Runtime:
    env = {
        "ATWINTOLOGY_HOME": str(home),
        "ATWINTOLOGY_EMBED_PROVIDER": "hash",
        "ATWINTOLOGY_HASH_DIM": "64",
        "ATWINTOLOGY_LLM_PROVIDER": "none",
    }
    return build_runtime(load_config(home=home, env=env))


def _sqlite_snapshot(path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(str(path))
    try:
        integrity = [str(row[0]) for row in conn.execute("PRAGMA integrity_check").fetchall()]
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        counts = {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in TABLES
        }
        owner = conn.execute("SELECT label FROM owners WHERE id = 'drill'").fetchone()
        observation = conn.execute(
            "SELECT text FROM observations ORDER BY id LIMIT 1"
        ).fetchone()
        definition = conn.execute("SELECT definition FROM senses ORDER BY id LIMIT 1").fetchone()
        credential = conn.execute(
            "SELECT token_hash, token_prefix FROM credentials ORDER BY created_at LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    return {
        "integrity": integrity,
        "user_version": version,
        "counts": counts,
        "owner_label": owner[0] if owner is not None else None,
        "observation_text": observation[0] if observation is not None else None,
        "definition": definition[0] if definition is not None else None,
        "credential_hash": credential[0] if credential is not None else None,
        "credential_prefix": credential[1] if credential is not None else None,
    }


def validate_backup(path: Path) -> dict[str, Any]:
    """Refuse a backup that is missing, unreadable, corrupt, or not a store."""
    path = Path(path).expanduser()
    if not path.is_file():
        raise BackupDrillError("backup file does not exist")
    for suffix in ("-wal", "-shm", "-journal"):
        if Path(str(path) + suffix).exists():
            raise BackupDrillError(
                "backup has SQLite sidecar files; checkpoint it into one standalone file"
            )
    try:
        manifest = verify_backup_manifest(path)
    except StorageError as exc:
        raise BackupDrillError(str(exc)) from exc
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            integrity = [
                str(row[0]) for row in conn.execute("PRAGMA integrity_check").fetchall()
            ]
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            tables = {
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise BackupDrillError("backup is not a readable SQLite database") from exc
    if integrity != ["ok"]:
        raise BackupDrillError("backup integrity check failed: " + "; ".join(integrity[:3]))
    if not 1 <= version <= CURRENT_SCHEMA:
        raise BackupDrillError(f"backup schema version {version} is not supported")
    if int(manifest.get("user_version", -1)) != version:
        raise BackupDrillError("backup manifest schema version does not match the database")
    required = set(TABLES) if version == CURRENT_SCHEMA else {
        "owners",
        "lexicons",
        "terms",
        "senses",
        "observations",
        "credentials",
        "meta",
    }
    missing = required - tables
    if missing:
        raise BackupDrillError("backup is missing tables: " + ", ".join(sorted(missing)))
    return {
        "path": str(path),
        "integrity": "ok",
        "user_version": version,
        "sha256": str(manifest["sha256"]),
        "bytes": int(manifest["bytes"]),
    }


def restore_backup(backup_path: Path, home: Path) -> Path:
    """Validate a backup, then atomically install it as a fresh home's store."""
    backup_path = Path(backup_path).expanduser()
    home = Path(home).expanduser()
    validation = validate_backup(backup_path)
    home.mkdir(parents=True, exist_ok=True)
    target = home / "lexicon.db"
    if target.exists():
        raise BackupDrillError("restore target already exists")
    for suffix in ("-wal", "-shm", "-journal"):
        if Path(str(target) + suffix).exists():
            raise BackupDrillError(
                "restore target has SQLite sidecar files; choose a clean home"
            )
    descriptor, staging_name = tempfile.mkstemp(
        prefix="lexicon-", suffix=".db.tmp", dir=str(home)
    )
    os.close(descriptor)
    staging = Path(staging_name)
    try:
        shutil.copyfile(backup_path, staging)
        with staging.open("rb+") as handle:
            os.fsync(handle.fileno())
        staged_sha256, staged_bytes = _file_digest(staging)
        if (
            staged_sha256 != validation["sha256"]
            or staged_bytes != validation["bytes"]
        ):
            raise BackupDrillError("restore staging copy does not match the validated backup")
        os.replace(staging, target)
        if hasattr(os, "O_DIRECTORY"):
            directory = os.open(str(home), os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if staging.exists():
            staging.unlink()
    return target


def _rejects(call: Callable[[], Any], expected: type[BaseException]) -> tuple[bool, str]:
    try:
        call()
    except expected as exc:
        return True, f"{type(exc).__name__}: {exc}"
    except Exception as exc:  # noqa: BLE001 - the drill reports the unexpected failure
        return False, f"unexpected {type(exc).__name__}: {exc}"
    return False, "no error raised"


def _check(checks: dict[str, Any], name: str, ok: bool, **details: Any) -> None:
    checks[name] = {"ok": bool(ok), **details}


def _drill(work_dir: Path) -> dict[str, Any]:
    checks: dict[str, Any] = {}
    summary: dict[str, Any] = {
        "ok": False,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checks": checks,
    }
    started = time.monotonic()
    source: Runtime | None = None
    source_home = work_dir / "source-home"
    restored_home = work_dir / "restored-home"
    backup_path = work_dir / "backup.db"
    token = ""
    source_snapshot: dict[str, Any] | None = None
    try:
        source = _runtime(source_home)
        service = source.service
        service.create_owner("drill")
        service.ingest(
            owner="drill",
            text="The backup drill checks a durable lexicon.",
            definitions=[
                {"term": "backup", "definition": "a restorable copy of the store"}
            ],
        )
        identity = service.create_credential(
            "drill", kind="agent", model="drill-model", label="backup drill"
        )
        token = identity["token"]
        backup_path = service.db.backup(backup_path)
        _check(
            checks,
            "backup_created",
            backup_path.is_file(),
            path=str(backup_path),
            bytes=backup_path.stat().st_size if backup_path.is_file() else 0,
        )
        source.close()
        source = None
        source_snapshot = _sqlite_snapshot(source_home / "lexicon.db")
        summary["source"] = source_snapshot

        validation = validate_backup(backup_path)
        backup_snapshot = _sqlite_snapshot(backup_path)
        summary["backup"] = backup_snapshot
        _check(
            checks,
            "backup_integrity",
            backup_snapshot["integrity"] == ["ok"]
            and backup_snapshot["user_version"] == CURRENT_SCHEMA,
            integrity=backup_snapshot["integrity"],
            user_version=backup_snapshot["user_version"],
        )
        _check(
            checks,
            "backup_matches_source",
            backup_snapshot == source_snapshot,
        )
        expected_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        _check(
            checks,
            "credential_is_hashed",
            backup_snapshot["credential_hash"] == expected_hash
            and backup_snapshot["credential_prefix"] == token[:12]
            and token.encode("utf-8") not in _file_bytes(backup_path),
        )

        restored_target = restore_backup(backup_path, restored_home)
        _check(
            checks,
            "restore_created",
            restored_target.is_file(),
            path=str(restored_target),
            bytes=restored_target.stat().st_size if restored_target.is_file() else 0,
        )
        restored = _runtime(restored_home)
        try:
            restored_status = restored.service.status()
            restored_snapshot = _sqlite_snapshot(restored_home / "lexicon.db")
        finally:
            restored.close()
        summary["restored"] = restored_snapshot
        _check(
            checks,
            "restored_opens",
            restored_status["name"] == "ATWINtology"
            and restored_status["counts"]["owners"] >= 1,
            counts=restored_status["counts"],
        )
        _check(
            checks,
            "restored_matches_backup",
            restored_snapshot == backup_snapshot,
        )

        missing_target = work_dir / "missing-source-backup.db"
        ok, detail = _rejects(
            lambda: Database(work_dir / "missing-source.db").backup(missing_target),
            StorageError,
        )
        _check(
            checks,
            "missing_source_rejected",
            ok and not missing_target.exists(),
            error=detail,
        )

        empty_source = work_dir / "empty-source.db"
        empty_source.write_bytes(b"")
        ok, detail = _rejects(
            lambda: Database(empty_source).backup(work_dir / "empty-source-backup.db"),
            StorageError,
        )
        _check(
            checks,
            "uninitialized_source_rejected",
            ok and not (work_dir / "empty-source-backup.db").exists(),
            error=detail,
        )

        ok, detail = _rejects(
            lambda: restore_backup(work_dir / "absent-backup.db", work_dir / "missing-restore-home"),
            BackupDrillError,
        )
        _check(
            checks,
            "missing_backup_rejected",
            ok and not (work_dir / "missing-restore-home" / "lexicon.db").exists(),
            error=detail,
        )

        corrupt = work_dir / "corrupt-backup.db"
        corrupt.write_bytes(b"not a sqlite database\n")
        ok, detail = _rejects(lambda: validate_backup(corrupt), BackupDrillError)
        _check(checks, "corrupt_backup_rejected", ok, error=detail)
        ok, detail = _rejects(
            lambda: restore_backup(corrupt, work_dir / "corrupt-restore-home"),
            BackupDrillError,
        )
        _check(
            checks,
            "corrupt_restore_rejected",
            ok and not (work_dir / "corrupt-restore-home" / "lexicon.db").exists(),
            error=detail,
        )
        ok, detail = _rejects(lambda: Database(corrupt).initialize(), StorageError)
        _check(checks, "corrupt_initialize_rejected", ok, error=detail)

        summary["validation"] = validation
        summary["ok"] = all(check["ok"] for check in checks.values())
        if not summary["ok"]:
            summary["error"] = {
                "type": "DrillCheckFailed",
                "message": "one or more backup drill checks failed",
            }
    except Exception as exc:  # noqa: BLE001 - always emit a JSON summary
        summary["ok"] = False
        summary["error"] = {"type": type(exc).__name__, "message": str(exc)}
    finally:
        if source is not None:
            source.close()
        summary["duration_ms"] = round((time.monotonic() - started) * 1000, 1)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create, restore, and verify an isolated ATWINtology backup."
    )
    parser.add_argument(
        "--work-dir",
        default=None,
        help="directory for drill artifacts (default: a temporary directory)",
    )
    args = parser.parse_args(argv)
    if args.work_dir:
        summary = _drill(Path(args.work_dir).expanduser())
    else:
        with tempfile.TemporaryDirectory(prefix="atwintology-backup-drill-") as temporary:
            summary = _drill(Path(temporary))
    print(json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=True))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
