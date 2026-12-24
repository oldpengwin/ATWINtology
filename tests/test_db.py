from __future__ import annotations

import sqlite3

import pytest

from atwintology.db import CURRENT_SCHEMA, Database
from atwintology.errors import StorageError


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
        "sense_approvals",
        "handoffs",
        "taxonomy_classes",
        "sense_classes",
        "term_contentions",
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


def test_v4_to_current_backfills_approvals_for_existing_human_definitions(tmp_path):
    from conftest import make_runtime

    runtime = make_runtime(tmp_path)
    try:
        human = runtime.service.define(
            owner="alice",
            scope="human",
            term="safe",
            definition="covered by tests and reversible",
        )
        agent = runtime.service.define(
            owner="alice",
            scope="agent",
            model="atlas",
            term="safe",
            definition="reversible only",
        )
        path = runtime.config.db_path
        revision_id = runtime.service.db.connection().execute(
            "SELECT current_revision_id FROM senses WHERE id = ?",
            (human["sense_id"],),
        ).fetchone()[0]
    finally:
        runtime.close()
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("DROP VIEW v_sense_index")
        connection.execute("DROP TABLE sense_approvals")
        connection.execute(
            "CREATE TABLE senses_v4 ("
            "id INTEGER PRIMARY KEY, "
            "term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE, "
            "current_revision_id INTEGER, definition TEXT NOT NULL, "
            "definition_vector BLOB NOT NULL, dim INTEGER NOT NULL, "
            "source TEXT NOT NULL, model TEXT, "
            "confidence REAL NOT NULL DEFAULT 0.5 CHECK (confidence BETWEEN 0 AND 1), "
            "usage_count INTEGER NOT NULL DEFAULT 0, context_vector BLOB, "
            "context_count INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, "
            "updated_at INTEGER NOT NULL, first_seen INTEGER NOT NULL, "
            "last_seen INTEGER NOT NULL)"
        )
        connection.execute(
            "INSERT INTO senses_v4 (id, term_id, current_revision_id, definition, "
            "definition_vector, dim, source, model, confidence, usage_count, "
            "context_vector, context_count, created_at, updated_at, first_seen, last_seen) "
            "SELECT id, term_id, current_revision_id, definition, definition_vector, "
            "dim, source, model, confidence, usage_count, context_vector, "
            "context_count, created_at, updated_at, first_seen, last_seen FROM senses"
        )
        connection.execute("DROP TABLE senses")
        connection.execute("ALTER TABLE senses_v4 RENAME TO senses")
        connection.execute("CREATE INDEX idx_senses_term ON senses (term_id)")
        connection.execute("CREATE INDEX idx_senses_created ON senses (created_at)")
        connection.execute("PRAGMA user_version = 4")
        connection.commit()
    finally:
        connection.close()
    migrated = Database(path)
    migrated.initialize()
    try:
        connection = migrated.connection()
        assert connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA
        approvals = connection.execute(
            "SELECT sense_id, revision_id, decision, approver, note "
            "FROM sense_approvals"
        ).fetchall()
        assert len(approvals) == 1
        assert int(approvals[0]["sense_id"]) == int(human["sense_id"])
        assert int(approvals[0]["revision_id"]) == int(revision_id)
        assert approvals[0]["decision"] == "approve"
        assert approvals[0]["approver"] == "migration"
        assert "Grandfathered" in approvals[0]["note"]
        pointer = connection.execute(
            "SELECT approved_revision_id FROM senses WHERE id = ?",
            (human["sense_id"],),
        ).fetchone()[0]
        assert int(pointer) == int(revision_id)
        agent_pointer = connection.execute(
            "SELECT approved_revision_id FROM senses WHERE id = ?",
            (agent["sense_id"],),
        ).fetchone()[0]
        assert agent_pointer is None
        view = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'view' "
            "AND name = 'v_sense_index'"
        ).fetchone()
        assert view is not None
    finally:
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
