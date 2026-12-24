from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from atwintology.db import (
    CURRENT_SCHEMA,
    Database,
    backup_manifest_path,
    write_backup_manifest,
)
from atwintology.errors import StorageError
from conftest import make_runtime

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "backup_drill.py"


def _load_drill():
    spec = importlib.util.spec_from_file_location("backup_drill", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _content_snapshot(path: Path) -> dict[str, object]:
    """Read the content that must survive a backup and restore."""
    conn = sqlite3.connect(str(path))
    try:
        integrity = [
            str(row[0]) for row in conn.execute("PRAGMA integrity_check").fetchall()
        ]
        snapshot: dict[str, object] = {"integrity": integrity}
        for table in (
            "observations",
            "credentials",
            "language_events",
            "sense_revisions",
        ):
            snapshot[table] = conn.execute(
                f"SELECT * FROM {table} ORDER BY rowid"
            ).fetchall()
        return snapshot
    finally:
        conn.close()


def test_backup_requires_an_existing_initialized_source_and_refuses_self(tmp_path):
    missing = tmp_path / "missing.db"
    target = tmp_path / "backup.db"
    with pytest.raises(StorageError):
        Database(missing).backup(target)
    assert not missing.exists()
    assert not target.exists()

    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    with pytest.raises(StorageError):
        Database(empty).backup(target)
    assert not target.exists()

    store = tmp_path / "store.db"
    db = Database(store)
    db.initialize()
    with db.transaction():
        db.connection().execute(
            "INSERT INTO owners (id, label, created_at) VALUES ('alice', 'Alice', 1)"
        )
    with pytest.raises(StorageError):
        db.backup(store)
    assert db.connection().execute("SELECT label FROM owners WHERE id = 'alice'").fetchone()[0] == "Alice"
    db.close()


def test_cli_backup_of_a_missing_store_creates_nothing(tmp_path):
    home = tmp_path / "missing-home"
    target = tmp_path / "backup.db"
    env = os.environ.copy()
    env.update(
        {
            "ATWINTOLOGY_HOME": str(home),
            "ATWINTOLOGY_EMBED_PROVIDER": "hash",
            "ATWINTOLOGY_HASH_DIM": "64",
            "ATWINTOLOGY_LLM_PROVIDER": "none",
        }
    )
    result = subprocess.run(
        [sys.executable, "-m", "atwintology", "backup", str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
    )
    assert result.returncode != 0
    assert "database file does not exist" in result.stderr
    assert not target.exists()
    assert not (home / "lexicon.db").exists()


def test_cli_backup_copies_an_existing_store(tmp_path):
    home = tmp_path / "home"
    runtime = make_runtime(home)
    try:
        runtime.service.create_owner("alice")
    finally:
        runtime.close()
    target = tmp_path / "cli-backup.db"
    env = os.environ.copy()
    env.update(
        {
            "ATWINTOLOGY_HOME": str(home),
            "ATWINTOLOGY_EMBED_PROVIDER": "hash",
            "ATWINTOLOGY_HASH_DIM": "64",
            "ATWINTOLOGY_LLM_PROVIDER": "none",
        }
    )
    result = subprocess.run(
        [sys.executable, "-m", "atwintology", "backup", str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(target)
    conn = sqlite3.connect(target)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT label FROM owners WHERE id = 'alice'").fetchone()[0]
    finally:
        conn.close()


def test_backup_round_trip_preserves_integrity_and_content(tmp_path):
    source_home = tmp_path / "source-home"
    runtime = make_runtime(source_home)
    try:
        service = runtime.service
        service.create_owner("alice")
        service.ingest(
            owner="alice",
            text="The rigorous review is useful.",
            definitions=[{"term": "rigorous", "definition": "thorough"}],
        )
        identity = service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="round trip"
        )
        token = identity["token"]
        backup = service.db.backup(tmp_path / "backup.db")
    finally:
        runtime.close()

    conn = sqlite3.connect(backup)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA
        assert (
            conn.execute("SELECT text FROM observations").fetchone()[0]
            == "The rigorous review is useful."
        )
        assert (
            conn.execute("SELECT definition FROM senses").fetchone()[0] == "thorough"
        )
        row = conn.execute(
            "SELECT token_hash, token_prefix FROM credentials WHERE id = ?",
            (identity["id"],),
        ).fetchone()
        assert row[0] == hashlib.sha256(token.encode("utf-8")).hexdigest()
        assert row[1] == token[:12]
    finally:
        conn.close()
    assert token.encode("utf-8") not in backup.read_bytes()

    restored_home = tmp_path / "restored-home"
    restored_home.mkdir()
    shutil.copyfile(backup, restored_home / "lexicon.db")
    restored = make_runtime(restored_home)
    try:
        status = restored.service.status()
        assert status["counts"]["owners"] == 1
        assert status["counts"]["observations"] == 1
        assert status["counts"]["credentials"] == 1
        assert [item["id"] for item in restored.service.list_credentials("alice")] == [
            identity["id"]
        ]
        assert restored.service.authenticate(token) is not None
        observations = restored.retrieval.observations(
            "alice", scope="human", limit=10
        )
        assert observations[0]["text"] == "The rigorous review is useful."
    finally:
        restored.close()


def test_backup_drill_emits_machine_readable_json(tmp_path):
    work_dir = tmp_path / "drill"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--work-dir", str(work_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        timeout=180,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    checks = payload["checks"]
    for name in (
        "backup_created",
        "backup_integrity",
        "backup_matches_source",
        "credential_is_hashed",
        "restore_created",
        "restored_opens",
        "restored_matches_backup",
        "missing_source_rejected",
        "uninitialized_source_rejected",
        "missing_backup_rejected",
        "corrupt_backup_rejected",
        "corrupt_restore_rejected",
        "corrupt_initialize_rejected",
    ):
        assert checks[name]["ok"] is True, (name, checks[name])
    assert payload["backup"]["integrity"] == ["ok"]
    assert payload["backup"]["user_version"] == CURRENT_SCHEMA
    assert payload["restored"]["counts"]["observations"] == 1
    assert payload["restored"]["credential_hash"] == payload["source"]["credential_hash"]


def test_backup_drill_default_temporary_directory_cleans_up():
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        timeout=180,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["checks"]["corrupt_initialize_rejected"]["ok"] is True


def test_missing_and_corrupt_backups_fail_closed(tmp_path):
    drill = _load_drill()

    missing_home = tmp_path / "missing-restore-home"
    with pytest.raises(drill.BackupDrillError):
        drill.restore_backup(tmp_path / "missing-backup.db", missing_home)
    assert not (missing_home / "lexicon.db").exists()

    corrupt = tmp_path / "corrupt-backup.db"
    corrupt.write_bytes(b"not a sqlite database\n")
    with pytest.raises(drill.BackupDrillError):
        drill.validate_backup(corrupt)
    corrupt_home = tmp_path / "corrupt-restore-home"
    with pytest.raises(drill.BackupDrillError):
        drill.restore_backup(corrupt, corrupt_home)
    assert not (corrupt_home / "lexicon.db").exists()
    with pytest.raises(StorageError):
        Database(corrupt).initialize()


def test_corrupt_snapshot_copy_is_rejected_while_the_valid_backup_restores(tmp_path):
    drill = _load_drill()
    source_home = tmp_path / "source-home"
    runtime = make_runtime(source_home)
    try:
        service = runtime.service
        service.create_owner("alice")
        service.ingest(
            owner="alice",
            text="The lantern keeps its provenance.",
            definitions=[
                {
                    "term": "provenance",
                    "definition": "the source and history of a record",
                }
            ],
        )
        identity = service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="backup copy"
        )
        token = identity["token"]
        backup = service.db.backup(tmp_path / "backup.db")
    finally:
        runtime.close()

    source_snapshot = _content_snapshot(source_home / "lexicon.db")
    backup_snapshot = _content_snapshot(backup)
    assert backup_snapshot["integrity"] == ["ok"]
    assert backup_snapshot["language_events"]
    assert backup_snapshot["sense_revisions"]
    assert backup_snapshot == source_snapshot
    assert token.encode("utf-8") not in backup.read_bytes()

    corrupt_copy = tmp_path / "corrupt-copy.db"
    shutil.copyfile(backup, corrupt_copy)
    shutil.copyfile(backup_manifest_path(backup), backup_manifest_path(corrupt_copy))
    raw = bytearray(corrupt_copy.read_bytes())
    page_size = int.from_bytes(raw[16:18], "big")
    if page_size == 1:
        page_size = 65_536
    assert page_size >= 512
    assert len(raw) >= page_size * 2
    # Flip a whole allocated page while keeping the header and file size, so
    # this is a silently damaged snapshot rather than an obviously empty file.
    raw[page_size:page_size * 2] = b"\xa5" * page_size
    corrupt_copy.write_bytes(raw)

    with pytest.raises(drill.BackupDrillError):
        drill.validate_backup(corrupt_copy)
    invalid_home = tmp_path / "invalid-restore-home"
    with pytest.raises(drill.BackupDrillError):
        drill.restore_backup(corrupt_copy, invalid_home)
    assert not (invalid_home / "lexicon.db").exists()

    restored_home = tmp_path / "restored-home"
    restored_target = drill.restore_backup(backup, restored_home)
    assert restored_target == restored_home / "lexicon.db"
    restored_snapshot = _content_snapshot(restored_target)
    assert restored_snapshot == backup_snapshot

    restored = make_runtime(restored_home)
    try:
        assert restored.service.status()["counts"]["observations"] == 1
        assert restored.service.status()["counts"]["credentials"] == 1
        assert [row["id"] for row in restored.service.list_credentials("alice")] == [
            identity["id"]
        ]
        assert restored.service.authenticate(token) is not None
        observations = restored.retrieval.observations(
            "alice", scope="human", limit=10
        )
        assert observations[0]["text"] == "The lantern keeps its provenance."
    finally:
        restored.close()


def _backup_with_observation(tmp_path):
    source_home = tmp_path / "content-source"
    runtime = make_runtime(source_home)
    try:
        runtime.service.create_owner("alice")
        runtime.service.ingest(owner="alice", text="The lantern keeps its provenance.")
        backup = runtime.service.db.backup(tmp_path / "content-backup.db")
    finally:
        runtime.close()
    return backup


def test_backup_content_bitflip_is_rejected_even_when_integrity_check_passes(tmp_path):
    drill = _load_drill()
    backup = _backup_with_observation(tmp_path)
    corrupt = tmp_path / "content-bitflip.db"
    raw = bytearray(backup.read_bytes())
    needle = b"The lantern keeps its provenance."
    position = bytes(raw).find(needle)
    assert position >= 0
    raw[position] ^= 0x20
    corrupt.write_bytes(raw)
    shutil.copyfile(backup_manifest_path(backup), backup_manifest_path(corrupt))
    integrity = sqlite3.connect(corrupt).execute("PRAGMA integrity_check").fetchone()[0]
    assert integrity == "ok"
    with pytest.raises(drill.BackupDrillError):
        drill.validate_backup(corrupt)


def test_backup_missing_required_table_is_rejected(tmp_path):
    drill = _load_drill()
    backup = _backup_with_observation(tmp_path)
    missing = tmp_path / "missing-table.db"
    shutil.copyfile(backup, missing)
    conn = sqlite3.connect(missing)
    try:
        conn.execute("DROP TABLE language_events")
        conn.commit()
    finally:
        conn.close()
    write_backup_manifest(missing, user_version=CURRENT_SCHEMA)
    with pytest.raises(drill.BackupDrillError):
        drill.validate_backup(missing)


def test_restore_rejects_a_stale_wal_sidecar_in_the_target_home(tmp_path):
    drill = _load_drill()
    backup = _backup_with_observation(tmp_path)
    home = tmp_path / "sidecar-restore"
    home.mkdir()
    (home / "lexicon.db-wal").write_bytes(b"stale wal frames")
    with pytest.raises(drill.BackupDrillError):
        drill.restore_backup(backup, home)
    assert not (home / "lexicon.db").exists()
