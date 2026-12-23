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
