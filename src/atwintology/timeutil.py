"""Time conversion shared by ingestion, trends, and the API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .errors import ValidationError

UTC = timezone.utc
MIN_EPOCH_MS = 0  # 1970-01-01T00:00:00Z
MAX_EPOCH_MS = 4_102_444_800_000  # 2100-01-01T00:00:00Z


def _validate_epoch_ms(epoch_ms: int, field: str) -> int:
    if not (MIN_EPOCH_MS <= epoch_ms <= MAX_EPOCH_MS):
        raise ValidationError(
            f"{field} must be between 1970-01-01 and 2100-01-01 UTC",
            hint="Use an ISO 8601 string such as 2026-01-31T09:30:00Z or a valid epoch timestamp.",
        )
    return epoch_ms


def now_ms() -> int:
    return int(datetime.now(tz=UTC).timestamp() * 1000)


def parse_timestamp(value: Any, *, field: str = "observed_at") -> int:
    """Return UTC epoch milliseconds from an ISO string, number, or None."""
    if value is None or value == "":
        return now_ms()
    if isinstance(value, bool):
        raise ValidationError(f"{field} must be a timestamp")
    if isinstance(value, (int, float)):
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            raise ValidationError(f"{field} must be a finite timestamp")
        epoch_ms = int(number) if abs(number) > 10_000_000_000 else int(number * 1000)
        return _validate_epoch_ms(epoch_ms, field)
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a timestamp")
    text = value.strip()
    if not text:
        return now_ms()
    try:
        if text.isdigit():
            num = int(text)
            epoch_ms = num if num > 10_000_000_000 else num * 1000
        else:
            epoch_ms = _from_iso(text)
    except (ValueError, OverflowError) as exc:
        raise ValidationError(
            f"{field} is not a valid ISO 8601 time or epoch",
            hint="Use an ISO 8601 string such as 2026-01-31T09:30:00Z or epoch seconds.",
        ) from exc
    return _validate_epoch_ms(epoch_ms, field)


def _from_iso(text: str) -> int:
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return int(parsed.timestamp() * 1000)


def minute_token(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000, tz=UTC).strftime("%Y%m%d%H%M")


def minute_prefix(epoch_ms: int, precision: str) -> str:
    fmt = {"hour": "%Y%m%d%H", "day": "%Y%m%d", "week": "%G%V", "month": "%Y%m"}[precision]
    return datetime.fromtimestamp(epoch_ms / 1000, tz=UTC).strftime(fmt)


def iso_utc(epoch_ms: int) -> str:
    return (
        datetime.fromtimestamp(epoch_ms / 1000, tz=UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def display_date(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000, tz=UTC).strftime("%Y-%m-%d")


def start_of_day_ms(epoch_ms: int) -> int:
    dt = datetime.fromtimestamp(epoch_ms / 1000, tz=UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return int(dt.timestamp() * 1000)
