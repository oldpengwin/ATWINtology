"""Bounded, idempotent harvesting of code and transcript text."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess  # nosec B404
from pathlib import Path
from typing import Any, Iterable

MAX_HARVEST_CHARS = 12_000
MAX_TRANSCRIPT_READ = 512_000
GIT_TIMEOUT_SECONDS = 10


def _git(repo: Path, args: list[str]) -> str:
    git = shutil.which("git")
    if not git:
        return ""
    try:
        result = subprocess.run(  # nosec B603
            [git, "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout or ""


def _tail(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[-limit:]


def collect_git_sources(
    repo: str | Path, *, max_chars: int = MAX_HARVEST_CHARS
) -> list[tuple[str, str, str]]:
    """Return (label, source, text) for the working tree and the last commit."""
    root = Path(repo).expanduser()
    if not root.is_dir():
        return []
    sources: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    candidates = (
        ("git-diff", ["diff", "--unified=0", "--no-color", "--no-ext-diff"]),
        ("git-staged", ["diff", "--cached", "--unified=0", "--no-color", "--no-ext-diff"]),
        ("git-last-commit", ["show", "--format=", "--unified=0", "--no-color", "--no-ext-diff", "HEAD"]),
    )
    for label, args in candidates:
        text = _git(root, args).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        sources.append((label, "code", _tail(text, max_chars)))
    message = _git(root, ["log", "-1", "--format=%B"]).strip()
    if message:
        sources.append(("git-commit-message", "doc", _tail(message, min(max_chars, 2000))))
    return sources


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        for key in ("text", "content", "message"):
            if key in content:
                value = _content_text(content[key])
                if value:
                    return value
        return ""
    if isinstance(content, list):
        parts = [_content_text(item) for item in content]
        return "\n".join(part for part in parts if part)
    return ""


def collect_transcript(
    path: str | Path, *, max_chars: int = MAX_HARVEST_CHARS
) -> str:
    """Read a Claude/agent transcript tail, extracting message text when JSONL."""
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        return ""
    try:
        with file_path.open("rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(0, handle.tell() - MAX_TRANSCRIPT_READ))
            raw = handle.read()
    except OSError:
        return ""
    text = raw.decode("utf-8", errors="replace")
    pieces: list[str] = []
    for line in text.splitlines()[-120:]:
        try:
            item = json.loads(line)
        except (TypeError, ValueError):
            pieces.append(line)
            continue
        if not isinstance(item, dict):
            continue
        message = item.get("message")
        extracted = _content_text(message) if message is not None else _content_text(item)
        if extracted:
            pieces.append(extracted)
    result = "\n".join(pieces).strip()
    if not result:
        result = text
    return _tail(result, max_chars)


def _harvest_id(
    *, owner: str, scope: str, model: str | None, label: str, text: str
) -> str:
    digest = hashlib.sha256(
        f"{owner}\0{scope}\0{model or ''}\0{label}\0{text}".encode("utf-8")
    ).hexdigest()
    return f"harv_{digest[:32]}"


def harvest_source(
    runtime: Any,
    *,
    owner: str,
    scope: str,
    model: str | None,
    label: str,
    source: str,
    text: str,
) -> dict[str, Any]:
    """Ingest one bounded source with extraction and a deterministic inbox id."""
    if not text.strip():
        return {"label": label, "ingested": False, "reason": "empty"}
    if not runtime.service.models.has_chat:
        return {
            "label": label,
            "ingested": False,
            "reason": "no_chat_model",
            "hint": "Configure a local chat model before automatic harvesting.",
        }
    author_kind = "agent" if scope == "agent" else "human"
    model_value = model if author_kind == "agent" else None
    inbox_id = _harvest_id(
        owner=owner,
        scope=scope,
        model=model_value,
        label=label,
        text=text,
    )
    result = runtime.service.ingest(
        owner=owner,
        text=text,
        author_kind=author_kind,
        author_name="harvest",
        model=model_value,
        role="assistant" if author_kind == "agent" else None,
        source=source,
        conversation_id=f"harvest:{label}",
        extract=True,
        metadata={"harvest": {"label": label, "source": source}},
        inbox_id=inbox_id,
    )
    return {
        "label": label,
        "ingested": True,
        "duplicate": bool(result.get("duplicate")),
        "observation_id": result.get("observation_id"),
        "definitions": result.get("definitions", 0),
        "warnings": result.get("warnings", []),
        "degraded": bool(result.get("degraded")),
    }


def harvest_all(
    runtime: Any,
    sources: Iterable[tuple[str, str, str]],
    *,
    owner: str,
    scope: str,
    model: str | None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for label, source, text in sources:
        results.append(
            harvest_source(
                runtime,
                owner=owner,
                scope=scope,
                model=model,
                label=label,
                source=source,
                text=text,
            )
        )
    return results
