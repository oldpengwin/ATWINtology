"""Git-branch and worktree workspace isolation with definition-level merge."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess  # nosec B404
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from .config import Config, WORKSPACE_RE, workspace_db_path
from .errors import StorageError, ValidationError

MANIFEST_VERSION = 1


def _safe_branch(branch: str) -> str:
    value = str(branch or "").strip()
    if not value:
        return "main"
    if value in {"main", "master"}:
        return "main"
    if WORKSPACE_RE.fullmatch(value):
        return value
    cleaned = re.sub(r"[^A-Za-z0-9._/-]+", "-", value).strip("-/.")
    if not cleaned or not cleaned[0].isalnum():
        cleaned = "branch-" + cleaned
    cleaned = cleaned[:100].rstrip("-/.")
    return cleaned or "main"


def detect_git_workspace(path: str | Path | None = None) -> str:
    """Return a stable workspace name for the current git branch/worktree."""
    root = Path(path or os.getcwd()).expanduser()
    git = shutil.which("git")
    if not git:
        return "main"
    try:
        result = subprocess.run(  # nosec B603
            [git, "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "main"
    branch = (result.stdout or "").strip()
    if result.returncode == 0 and branch:
        if branch == "HEAD":
            try:
                sha = subprocess.run(  # nosec
                    [git, "-C", str(root), "rev-parse", "--short=12", "HEAD"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                    check=False,
                ).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                sha = ""
            return _safe_branch("detached-" + sha) if sha else "main"
        return _safe_branch(branch)
    return "main"


def _manifest_path(config: Config) -> Path:
    return config.db_path.parent / "base.json"


def _expected_path(config: Config, workspace: str) -> Path:
    return workspace_db_path(config.home, workspace)


def _max_ids(db_path: Path) -> dict[str, int]:
    conn = sqlite3.connect(db_path)
    try:
        result = {}
        for key, table in (
            ("base_revision_id", "sense_revisions"),
            ("base_sense_id", "senses"),
            ("base_term_id", "terms"),
        ):
            row = conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM {table}").fetchone()
            result[key] = int(row[0]) if row else 0
        return result
    finally:
        conn.close()


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def prepare_workspace(config: Config) -> None:
    """Copy the main store into a new branch workspace and record its base."""
    if config.workspace == "main":
        return
    if config.db_path != _expected_path(config, config.workspace):
        # An explicit ATWINTOLOGY_DB wins; do not silently redirect it.
        return
    target = config.db_path
    if target.exists():
        return
    main_path = _expected_path(config, "main")
    if not main_path.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + f".{os.getpid()}.copying")
    try:
        source = sqlite3.connect(main_path)
        destination = sqlite3.connect(temp)
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()
        os.replace(temp, target)
    except sqlite3.Error as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise StorageError(
            "Could not create the workspace store from main",
            hint="Check the home directory and retry the workspace init.",
        ) from exc
    manifest = {
        "version": MANIFEST_VERSION,
        "workspace": config.workspace,
        "created_at": int(time.time() * 1000),
        **_max_ids(target),
    }
    _write_json_atomic(_manifest_path(config), manifest)


def read_manifest(config: Config) -> dict[str, Any]:
    path = _manifest_path(config)
    if not path.is_file():
        raise ValidationError(
            "This workspace has no base manifest",
            hint="Recreate the workspace or initialize it from main before merging.",
        )
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError) as exc:
        raise ValidationError("The workspace base manifest is not readable") from exc
    if not isinstance(value, dict) or value.get("version") != MANIFEST_VERSION:
        raise ValidationError("The workspace base manifest is not supported")
    return value


def list_workspaces(config: Config) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    main_path = _expected_path(config, "main")
    if main_path.is_file():
        found.append(
            {
                "workspace": "main",
                "db": str(main_path),
                "base": None,
            }
        )
    root = config.home / "workspaces"
    if root.is_dir():
        for child in sorted(root.iterdir()):
            db = child / "lexicon.db"
            if not db.is_file():
                continue
            manifest = child / "base.json"
            base: dict[str, Any] | None = None
            if manifest.is_file():
                try:
                    value = json.loads(manifest.read_text(encoding="utf-8"))
                    if isinstance(value, dict):
                        base = value
                except (OSError, TypeError, ValueError):
                    base = None
            found.append(
                {
                    "workspace": (base or {}).get("workspace", child.name),
                    "db": str(db),
                    "base": base,
                }
            )
    return found


def _source_changes(
    service: Any, owner: str, base_revision_id: int
) -> list[dict[str, Any]]:
    rows = service.db.connection().execute(
        "SELECT l.id AS lexicon_id, l.kind, l.model, t.norm, t.display, "
        "s.id AS sense_id, s.definition, s.approved_revision_id, "
        "ar.definition AS approved_definition, s.source "
        "FROM lexicons l JOIN terms t ON t.lexicon_id = l.id "
        "JOIN senses s ON s.term_id = t.id "
        "LEFT JOIN sense_revisions ar ON ar.id = s.approved_revision_id "
        "WHERE l.owner_id = ? AND s.source != 'surface' AND EXISTS ("
        "SELECT 1 FROM sense_revisions sr WHERE sr.sense_id = s.id AND sr.id > ?"
        ") ORDER BY s.id",
        (owner, base_revision_id),
    ).fetchall()
    governance = service.config.governance
    changes: list[dict[str, Any]] = []
    for row in rows:
        approved = row["approved_definition"]
        effective = (
            str(approved)
            if governance == "steward" and approved is not None
            else str(row["definition"])
        )
        if not effective.strip():
            continue
        changes.append(
            {
                "lexicon_id": str(row["lexicon_id"]),
                "kind": str(row["kind"]),
                "model": str(row["model"]) if row["model"] is not None else None,
                "norm": str(row["norm"]),
                "term": str(row["display"]),
                "sense_id": int(row["sense_id"]),
                "definition": effective,
            }
        )
    return changes


def _target_sense(target: Any, owner: str, sense_id: int) -> sqlite3.Row | None:
    return target.db.connection().execute(
        "SELECT s.id, s.definition, l.kind, l.model, t.norm, t.display, "
        "(SELECT COALESCE(MAX(sr.id), 0) FROM sense_revisions sr "
        " WHERE sr.sense_id = s.id) AS max_revision_id "
        "FROM senses s JOIN terms t ON t.id = s.term_id "
        "JOIN lexicons l ON l.id = t.lexicon_id "
        "WHERE l.owner_id = ? AND s.id = ?",
        (owner, sense_id),
    ).fetchone()


def _target_has_definition(
    target: Any, owner: str, kind: str, model: str | None, norm: str, definition: str
) -> bool:
    row = target.db.connection().execute(
        "SELECT 1 FROM senses s JOIN terms t ON t.id = s.term_id "
        "JOIN lexicons l ON l.id = t.lexicon_id "
        "WHERE l.owner_id = ? AND l.kind = ? AND COALESCE(l.model, '') = ? "
        "AND t.norm = ? AND s.definition = ? AND s.source != 'surface' LIMIT 1",
        (owner, kind, model or "", norm, definition),
    ).fetchone()
    return row is not None


def _merge_into_main(
    source_service: Any,
    target_service: Any,
    *,
    owner: str,
    source_workspace: str,
    strategy: str,
    base: dict[str, Any],
) -> list[dict[str, Any]]:
    base_revision_id = int(base.get("base_revision_id", 0))
    base_sense_id = int(base.get("base_sense_id", 0))
    changes = _source_changes(source_service, owner, base_revision_id)
    target = target_service
    results: list[dict[str, Any]] = []
    from .lexicon import Principal

    master = Principal(kind="master", owner_id=owner, model=None)
    for change in changes:
        sense_id = int(change["sense_id"])
        is_new = sense_id > base_sense_id
        current = _target_sense(target, owner, sense_id) if not is_new else None
        skip_reason = ""
        apply_mode = "new"
        apply_sense_id: int | None = None
        if not is_new and current is not None:
            if str(current["kind"]) != change["kind"] or (
                str(current["model"]) if current["model"] is not None else None
            ) != change["model"] or str(current["norm"]) != change["norm"]:
                current = None
            else:
                apply_mode = "update"
                apply_sense_id = sense_id
                if int(current["max_revision_id"]) > base_revision_id:
                    if strategy == "skip":
                        skip_reason = "main changed since the workspace started"
                    else:
                        skip_reason = ""
        if skip_reason:
            results.append(
                {
                    "term": change["term"],
                    "sense_id": sense_id,
                    "status": "skipped",
                    "reason": skip_reason,
                }
            )
            continue
        if is_new:
            if _target_has_definition(
                target,
                owner,
                change["kind"],
                change["model"],
                change["norm"],
                change["definition"],
            ):
                results.append(
                    {
                        "term": change["term"],
                        "sense_id": sense_id,
                        "status": "skipped",
                        "reason": "main already has the same definition",
                    }
                )
                continue
            apply_mode = "new"
            apply_sense_id = None
        elif current is None:
            apply_mode = "new"
            apply_sense_id = None
        result = target.define(
            owner=owner,
            scope=change["kind"],
            model=change["model"],
            term=change["term"],
            definition=change["definition"],
            source="manual" if change["kind"] == "human" else "agent",
            mode=apply_mode,
            sense_id=apply_sense_id,
            note=f"Merged from workspace {source_workspace}",
            principal=master,
        )
        results.append(
            {
                "term": change["term"],
                "sense_id": sense_id,
                "target_sense_id": result.get("sense_id"),
                "status": "applied",
                "definition": change["definition"],
            }
        )
    return results


def merge_workspace(
    config: Config,
    *,
    source_workspace: str,
    owner: str,
    strategy: str = "skip",
) -> dict[str, Any]:
    """Merge branch definition revisions into main for one owner."""
    source_workspace = str(source_workspace or "").strip()
    if not source_workspace or source_workspace == "main":
        raise ValidationError("merge needs a non-main source workspace")
    if strategy not in {"skip", "overwrite"}:
        raise ValidationError("merge strategy must be skip or overwrite")
    source_config = replace(
        config,
        workspace=source_workspace,
        db_path=_expected_path(config, source_workspace),
    )
    if not source_config.db_path.is_file():
        raise ValidationError(
            "The source workspace has no store",
            hint="Run an agent in that branch first, or select an existing workspace.",
        )
    base = read_manifest(source_config)
    target_config = replace(
        config,
        workspace="main",
        db_path=_expected_path(config, "main"),
    )
    from .app import build_runtime

    source_runtime = build_runtime(source_config)
    target_runtime = build_runtime(target_config)
    try:
        results = _merge_into_main(
            source_runtime.service,
            target_runtime.service,
            owner=owner,
            source_workspace=source_workspace,
            strategy=strategy,
            base=base,
        )
        applied = sum(1 for item in results if item["status"] == "applied")
        skipped = sum(1 for item in results if item["status"] == "skipped")
        return {
            "source_workspace": source_workspace,
            "target_workspace": "main",
            "owner": owner,
            "strategy": strategy,
            "applied": applied,
            "skipped": skipped,
            "results": results,
        }
    finally:
        source_runtime.close()
        target_runtime.close()
