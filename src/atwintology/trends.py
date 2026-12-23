"""Compact usage history, timestamp-token materialization, and trend queries."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

DAY_MS = 86_400_000
UTC = timezone.utc


def stamp_token(
    conn: sqlite3.Connection,
    term_id: int,
    *,
    limit: int = 256,
) -> dict[str, Any]:
    """Materialize the most recent uses as concatenated YYYYMMDDHHMM stamps."""
    total_row = conn.execute(
        "SELECT count FROM term_stats WHERE term_id = ?", (term_id,)
    ).fetchone()
    total = int(total_row["count"]) if total_row is not None else 0
    limit = max(1, min(int(limit), 4096))
    rows = conn.execute(
        "SELECT minute, count FROM term_minutes WHERE term_id = ? "
        "ORDER BY minute DESC LIMIT ?",
        (term_id, limit * 2),
    ).fetchall()
    picked: list[str] = []
    for row in rows:
        count = int(row["count"])
        for _ in range(count):
            picked.append(str(row["minute"]))
            if len(picked) >= limit:
                break
        if len(picked) >= limit:
            break
    picked.reverse()
    return {
        "token": "".join(picked),
        "stamps": len(picked),
        "total": total,
        "truncated": total > len(picked),
        "limit": limit,
    }


def _bucket_key(epoch_ms: int, bucket: str) -> str:
    dt = datetime.fromtimestamp(epoch_ms / 1000, tz=UTC)
    if bucket == "hour":
        return dt.strftime("%Y-%m-%dT%H:00Z")
    if bucket == "day":
        return dt.strftime("%Y-%m-%d")
    if bucket == "month":
        return dt.strftime("%Y-%m")
    if bucket == "week":
        monday = dt - timedelta(days=dt.weekday())
        return monday.strftime("%Y-%m-%d")
    raise ValueError("bucket must be hour, day, week, or month")


def _minute_to_epoch(minute: str) -> int:
    return int(
        datetime.strptime(minute, "%Y%m%d%H%M").replace(tzinfo=UTC).timestamp() * 1000
    )


def first_minute_for(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000, tz=UTC).strftime("%Y%m%d%H%M")


def term_timeline(
    conn: sqlite3.Connection,
    term_id: int,
    *,
    bucket: str = "day",
    start_ms: int | None = None,
    end_ms: int | None = None,
) -> list[dict[str, Any]]:
    clauses = ["term_id = ?"]
    params: list[Any] = [term_id]
    if start_ms is not None:
        clauses.append("minute >= ?")
        params.append(first_minute_for(start_ms))
    if end_ms is not None:
        clauses.append("minute <= ?")
        params.append(first_minute_for(end_ms))
    rows = conn.execute(
        f"SELECT minute, count FROM term_minutes WHERE {' AND '.join(clauses)} "
        "ORDER BY minute",
        params,
    ).fetchall()
    grouped: dict[str, int] = {}
    for row in rows:
        key = _bucket_key(_minute_to_epoch(str(row["minute"])), bucket)
        grouped[key] = grouped.get(key, 0) + int(row["count"])
    return [{"bucket": key, "count": grouped[key]} for key in sorted(grouped)]


def _minute_day(minute: str) -> str:
    return f"{minute[0:4]}-{minute[4:6]}-{minute[6:8]}"


def sparkline(
    conn: sqlite3.Connection,
    term_id: int,
    *,
    now_ms: int,
    days: int = 14,
) -> list[dict[str, Any]]:
    days = max(1, min(int(days), 365))
    start = datetime.fromtimestamp(now_ms / 1000, tz=UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(days=days - 1)
    rows = conn.execute(
        "SELECT minute, count FROM term_minutes WHERE term_id = ? AND minute >= ? "
        "ORDER BY minute",
        (term_id, start.strftime("%Y%m%d%H%M")),
    ).fetchall()
    grouped: dict[str, int] = {}
    for row in rows:
        key = _minute_day(str(row["minute"]))
        grouped[key] = grouped.get(key, 0) + int(row["count"])
    result = []
    for offset in range(days):
        day = (start + timedelta(days=offset)).strftime("%Y-%m-%d")
        result.append({"day": day, "count": grouped.get(day, 0)})
    return result


def recent_window_counts(
    conn: sqlite3.Connection, term_id: int, *, now_ms: int, window_days: int = 14
) -> tuple[int, int]:
    window = max(1, int(window_days))
    window_start = now_ms - window * DAY_MS
    recent_start = now_ms - max(1, window // 2) * DAY_MS
    rows = conn.execute(
        "SELECT minute, count FROM term_minutes WHERE term_id = ? AND minute >= ?",
        (term_id, first_minute_for(window_start)),
    ).fetchall()
    recent_start_minute = first_minute_for(recent_start)
    recent = 0
    prior = 0
    for row in rows:
        minute = str(row["minute"])
        count = int(row["count"])
        if minute >= recent_start_minute:
            recent += count
        else:
            prior += count
    return recent, prior


def term_activities(
    conn: sqlite3.Connection,
    term_ids: Iterable[int],
    *,
    now_ms: int,
    window_days: int = 14,
    spark_days: int = 14,
) -> dict[int, dict[str, Any]]:
    """Activity for many terms with two SQL queries instead of 3 per term."""
    ids = list(dict.fromkeys(int(term_id) for term_id in term_ids))
    if not ids:
        return {}
    window = max(1, min(int(window_days), 365))
    spark = max(1, min(int(spark_days), 365))
    day_start = datetime.fromtimestamp(now_ms / 1000, tz=UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    spark_start = day_start - timedelta(days=spark - 1)
    window_start = now_ms - window * DAY_MS
    query_start = min(spark_start, datetime.fromtimestamp(window_start / 1000, tz=UTC))
    query_start_minute = query_start.strftime("%Y%m%d%H%M")
    spark_start_minute = spark_start.strftime("%Y%m%d%H%M")
    half = max(1, window // 2)
    recent_start_minute = first_minute_for(now_ms - half * DAY_MS)
    stats: dict[int, sqlite3.Row] = {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        for row in conn.execute(
            f"SELECT term_id, count, first_seen, last_seen FROM term_stats "
            f"WHERE term_id IN ({marks})",
            chunk,
        ).fetchall():
            stats[int(row["term_id"])] = row
    spark_counts: dict[int, dict[str, int]] = {}
    recent: dict[int, int] = {}
    prior: dict[int, int] = {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        for row in conn.execute(
            f"SELECT term_id, minute, count FROM term_minutes "
            f"WHERE term_id IN ({marks}) AND minute >= ?",
            (*chunk, query_start_minute),
        ).fetchall():
            term_id = int(row["term_id"])
            minute = str(row["minute"])
            count = int(row["count"])
            if minute >= spark_start_minute:
                day = _minute_day(minute)
                bucket = spark_counts.setdefault(term_id, {})
                bucket[day] = bucket.get(day, 0) + count
            if minute >= recent_start_minute:
                recent[term_id] = recent.get(term_id, 0) + count
            else:
                prior[term_id] = prior.get(term_id, 0) + count
    result: dict[int, dict[str, Any]] = {}
    day_keys = [
        (spark_start + timedelta(days=offset)).strftime("%Y-%m-%d")
        for offset in range(spark)
    ]
    for term_id in ids:
        row = stats.get(term_id)
        spark_points = spark_counts.get(term_id, {})
        recent_count = int(recent.get(term_id, 0))
        prior_count = int(prior.get(term_id, 0))
        result[term_id] = {
            "total": int(row["count"]) if row is not None else 0,
            "first_seen": int(row["first_seen"]) if row is not None and row["first_seen"] else None,
            "last_seen": int(row["last_seen"]) if row is not None and row["last_seen"] else None,
            "recent": recent_count,
            "prior": prior_count,
            "velocity": round((recent_count + 1) / (prior_count + 1), 3),
            "spark": [
                {"day": day, "count": spark_points.get(day, 0)} for day in day_keys
            ],
        }
    return result


def term_activity(
    conn: sqlite3.Connection,
    term_id: int,
    *,
    now_ms: int,
    window_days: int = 14,
    spark_days: int = 14,
) -> dict[str, Any]:
    stats = conn.execute(
        "SELECT count, first_seen, last_seen FROM term_stats WHERE term_id = ?", (term_id,)
    ).fetchone()
    recent, prior = recent_window_counts(
        conn, term_id, now_ms=now_ms, window_days=window_days
    )
    return {
        "total": int(stats["count"]) if stats is not None else 0,
        "first_seen": int(stats["first_seen"]) if stats is not None and stats["first_seen"] else None,
        "last_seen": int(stats["last_seen"]) if stats is not None and stats["last_seen"] else None,
        "recent": recent,
        "prior": prior,
        "velocity": round((recent + 1) / (prior + 1), 3),
        "spark": sparkline(conn, term_id, now_ms=now_ms, days=spark_days),
    }


def _trending_rows(
    conn: sqlite3.Connection,
    lexicon_ids: Iterable[str],
    *,
    now_ms: int,
    window_days: int,
) -> list[sqlite3.Row]:
    ids = list(dict.fromkeys(lexicon_ids))
    if not ids:
        return []
    window_start = now_ms - max(1, int(window_days)) * DAY_MS
    placeholders = ",".join("?" for _ in ids)
    return conn.execute(
        "SELECT tm.minute, tm.count, t.id AS term_id, t.norm, t.display, "
        "t.lexicon_id "
        "FROM term_minutes tm JOIN terms t ON t.id = tm.term_id "
        f"WHERE t.lexicon_id IN ({placeholders}) AND tm.minute >= ?",
        (*ids, first_minute_for(window_start)),
    ).fetchall()


def trending(
    conn: sqlite3.Connection,
    lexicon_ids: Iterable[str],
    *,
    now_ms: int,
    window_days: int = 14,
    limit: int = 8,
    minimum_recent: int = 2,
) -> list[dict[str, Any]]:
    """Rising words in a resolved lexicon set, aggregated by normalized surface."""
    rows = _trending_rows(
        conn, lexicon_ids, now_ms=now_ms, window_days=window_days
    )
    if not rows:
        return []
    half = max(1, int(window_days) // 2)
    recent_start = now_ms - half * DAY_MS
    merged: dict[str, dict[str, Any]] = {}
    for row in rows:
        at = _minute_to_epoch(str(row["minute"]))
        count = int(row["count"])
        entry = merged.setdefault(
            str(row["norm"]),
            {
                "norm": str(row["norm"]),
                "term": str(row["display"]),
                "recent": 0,
                "prior": 0,
                "term_ids": set(),
            },
        )
        entry["term_ids"].add(int(row["term_id"]))
        if at >= recent_start:
            entry["recent"] += count
        else:
            entry["prior"] += count
    result = []
    for entry in merged.values():
        if entry["recent"] < minimum_recent:
            continue
        entry["velocity"] = round((entry["recent"] + 1) / (entry["prior"] + 1), 3)
        entry["term_ids"] = sorted(entry["term_ids"])
        result.append(entry)
    result.sort(key=lambda item: (-item["velocity"], -item["recent"], item["norm"]))
    return result[: max(1, min(int(limit), 50))]


def all_time_totals(
    conn: sqlite3.Connection, lexicon_ids: Iterable[str]
) -> list[dict[str, Any]]:
    ids = list(dict.fromkeys(lexicon_ids))
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT t.norm, t.display, SUM(s.count) AS total "
        "FROM term_stats s JOIN terms t ON t.id = s.term_id "
        f"WHERE t.lexicon_id IN ({placeholders}) GROUP BY t.norm "
        "ORDER BY total DESC LIMIT 20",
        ids,
    ).fetchall()
    return [
        {"term": str(row["display"]), "norm": str(row["norm"]), "total": int(row["total"])}
        for row in rows
    ]
