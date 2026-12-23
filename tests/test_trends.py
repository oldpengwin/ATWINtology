from __future__ import annotations

from atwintology.timeutil import minute_token
from atwintology.trends import (
    all_time_totals,
    sparkline,
    stamp_token,
    term_activities,
    term_activity,
    term_timeline,
    trending,
)


def _term_id(runtime, owner: str, norm: str) -> int:
    row = runtime.service.db.connection().execute(
        "SELECT t.id FROM terms t JOIN lexicons l ON l.id = t.lexicon_id "
        "WHERE l.owner_id = ? AND t.norm = ?",
        (owner, norm),
    ).fetchone()
    assert row is not None
    return int(row["id"])


def test_stamp_token_is_sorted_and_truncated(fake_runtime):
    base = 1_800_000_000_000
    service = fake_runtime.service
    service.ingest(
        owner="alice",
        text="review review review",
        observed_at=base,
        definitions=[{"term": "review", "definition": "a second set of eyes"}],
    )
    service.ingest(
        owner="alice",
        text="one more review",
        observed_at=base + 60_000,
        definitions=[{"term": "review", "definition": "a second set of eyes"}],
    )
    connection = service.db.connection()
    term_id = _term_id(fake_runtime, "alice", "review")
    full = stamp_token(connection, term_id, limit=99)
    assert full["total"] == 4
    assert full["token"] == (
        minute_token(base) * 3 + minute_token(base + 60_000)
    )
    limited = stamp_token(connection, term_id, limit=2)
    assert limited["truncated"] is True
    assert limited["stamps"] == 2
    assert limited["token"] == minute_token(base) + minute_token(base + 60_000)


def test_timeline_buckets_and_activity(fake_runtime):
    base = 1_800_000_000_000
    now = base + 20 * 86_400_000
    service = fake_runtime.service
    for days_ago in (10, 3, 1):
        service.ingest(
            owner="alice",
            text="rigorous review",
            observed_at=now - days_ago * 86_400_000,
            definitions=[{"term": "rigorous", "definition": "thorough"}],
        )
    connection = service.db.connection()
    term_id = _term_id(fake_runtime, "alice", "rigorous")
    timeline = term_timeline(connection, term_id, bucket="day", start_ms=now - 15 * 86_400_000, end_ms=now)
    assert len(timeline) == 3
    assert sum(item["count"] for item in timeline) == 3
    activity = term_activity(connection, term_id, now_ms=now)
    assert activity["total"] == 3
    assert activity["recent"] == 2
    assert activity["prior"] == 1
    assert activity["velocity"] == 1.5
    assert len(sparkline(connection, term_id, now_ms=now, days=14)) == 14


def test_trending_aggregates_and_ignores_one_off_noise(fake_runtime):
    base = 1_800_000_000_000
    service = fake_runtime.service
    connection = service.db.connection()
    for _ in range(3):
        service.ingest(
            owner="alice",
            text="rigorous rigorous",
            observed_at=base - 2 * 86_400_000,
            definitions=[{"term": "rigorous", "definition": "thorough"}],
        )
    service.ingest(
        owner="alice",
        text="spawn",
        observed_at=base - 1 * 86_400_000,
        definitions=[{"term": "spawn", "definition": "spawn twenty agents"}],
    )
    rows = trending(connection, ["human:alice"], now_ms=base, window_days=14, limit=5)
    assert [row["norm"] for row in rows] == ["rigorous"]
    assert rows[0]["recent"] == 6
    assert rows[0]["prior"] == 0


def test_batch_activity_matches_single_activity(fake_runtime):
    base = 1_800_000_000_000
    now = base + 20 * 86_400_000
    service = fake_runtime.service
    for index in range(4):
        service.ingest(
            owner="alice",
            text="rigorous review",
            observed_at=now - (index + 1) * 86_400_000,
            definitions=[{"term": "rigorous", "definition": "thorough"}],
        )
    connection = service.db.connection()
    term_id = _term_id(fake_runtime, "alice", "rigorous")
    single = term_activity(connection, term_id, now_ms=now, window_days=14, spark_days=14)
    batch = term_activities(
        connection, [term_id], now_ms=now, window_days=14, spark_days=14
    )[term_id]
    assert batch == single


def test_all_time_totals(fake_runtime):
    service = fake_runtime.service
    base = 1_800_000_000_000
    service.ingest(
        owner="alice",
        text="rigorous review",
        observed_at=base,
        definitions=[
            {"term": "rigorous", "definition": "thorough"},
            {"term": "review", "definition": "a second set of eyes"},
        ],
    )
    rows = all_time_totals(service.db.connection(), ["human:alice"])
    assert rows
    assert rows[0]["term"] in {"rigorous", "review", "Review"}
