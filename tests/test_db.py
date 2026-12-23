from __future__ import annotations

import sqlite3

import pytest

from atwintology.db import CURRENT_SCHEMA, Database
from atwintology.errors import StorageBusy, StorageError


def test_initialize_is_idempotent_and_creates_expected_tables(tmp_path):
    db = Database(tmp_path / "store.db")
    db.initialize()
    db.initialize()
    connection = db.connection()
    assert connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {
        "owners",
        "lexicons",
        "terms",
        "senses",
        "sense_revisions",
        "observations",
        "occurrences",
        "term_minutes",
        "clarifications",
        "sense_relations",
        "credentials",
        "meta",
        "language_events",
        "language_acts",
        "agent_cursors",
    }.issubset(tables)
    assert connection.execute("SELECT COUNT(*) FROM meta").fetchone()[0] >= 1


def test_transaction_rolls_back_on_failure(tmp_path):
    db = Database(tmp_path / "store.db")
    db.initialize()
    with pytest.raises(RuntimeError):
        with db.transaction():
            db.connection().execute(
                "INSERT INTO owners (id, label, created_at) VALUES ('alice', 'Alice', 1)"
            )
            raise RuntimeError("boom")
    assert db.connection().execute("SELECT COUNT(*) FROM owners").fetchone()[0] == 0


def test_backup_is_a_readable_copy(tmp_path):
    db = Database(tmp_path / "store.db")
    db.initialize()
    with db.transaction():
        db.connection().execute(
            "INSERT INTO owners (id, label, created_at) VALUES ('alice', 'Alice', 1)"
        )
    target = db.backup(tmp_path / "backup.db")
    copy = sqlite3.connect(target)
    try:
        assert copy.execute("SELECT label FROM owners WHERE id = 'alice'").fetchone()[0] == "Alice"
        assert copy.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA
    finally:
        copy.close()


def test_unknown_schema_version_is_refused(tmp_path):
    path = tmp_path / "future.db"
    db = Database(path)
    db.initialize()
    db.connection().execute("PRAGMA user_version = 999")
    db.close()
    with pytest.raises(StorageError):
        Database(path).initialize()


def test_v1_to_current_migrates_the_inbox_and_idempotency_columns(tmp_path):
    path = tmp_path / "migrate.db"
    db = Database(path)
    db.initialize()
    connection = db.connection()
    connection.execute("DROP TABLE inbox")
    connection.execute("DROP TABLE sense_vector_log")
    connection.execute("DROP TABLE language_events")
    connection.execute("DROP TABLE language_acts")
    connection.execute("DROP TABLE agent_cursors")
    connection.execute("DROP INDEX idx_observations_inbox")
    connection.execute("ALTER TABLE observations DROP COLUMN inbox_id")
    connection.execute("PRAGMA user_version = 1")
    db.close()
    migrated = Database(path)
    migrated.initialize()
    connection = migrated.connection()
    assert connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert "inbox" in tables
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(observations)").fetchall()
    }
    assert "inbox_id" in columns
    request_columns = {
        row[1] for row in connection.execute("PRAGMA table_info(inbox)").fetchall()
    }
    assert {"request_key", "request_hash", "available_at", "lease_token"} <= request_columns
    assert {"language_events", "language_acts", "agent_cursors"} <= tables
    migrated.close()


def test_v3_to_current_adds_the_language_mesh_tables(tmp_path):
    path = tmp_path / "v3.db"
    db = Database(path)
    db.initialize()
    connection = db.connection()
    connection.execute("DROP TABLE language_events")
    connection.execute("DROP TABLE language_acts")
    connection.execute("DROP TABLE agent_cursors")
    connection.execute("PRAGMA user_version = 3")
    db.close()
    migrated = Database(path)
    migrated.initialize()
    connection = migrated.connection()
    assert connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {"language_events", "language_acts", "agent_cursors"} <= tables
    migrated.close()
