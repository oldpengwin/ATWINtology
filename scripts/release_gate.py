#!/usr/bin/env python3
"""Verify the tag, ancestry, version, and required checks before a release."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

TAG_RE = re.compile(r"^v\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


class ReleaseGateError(RuntimeError):
    """A release cannot proceed from this tag."""


def parse_tag(tag: str) -> str:
    if not TAG_RE.fullmatch(tag):
        raise ReleaseGateError(f"release tag {tag!r} is not a vMAJOR.MINOR.PATCH tag")
    return tag[1:]


def load_required_checks(path: Path) -> tuple[str, list[dict[str, Any]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    branch = str(data["branch"])
    checks = list(data["checks"])
    if not checks:
        raise ReleaseGateError("required-checks file is empty")
    for item in checks:
        if not isinstance(item.get("context"), str) or not isinstance(
            item.get("app_id"), int
        ):
            raise ReleaseGateError("required checks need a context and integer app_id")
    return branch, checks


def verify_version(tag: str, pyproject: Path) -> str:
    version = str(tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"])
    if parse_tag(tag) != version:
        raise ReleaseGateError(
            f"tag {tag} does not match pyproject version {version}"
        )
    return version


def validate_required_checks(
    required: list[dict[str, Any]], runs: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Require the latest run for each context to be green and from the pinned app."""
    latest: dict[str, dict[str, Any]] = {}
    for run in runs:
        name = str(run.get("name") or "")
        if not name:
            continue
        run_id = int(run.get("id") or 0)
        current = latest.get(name)
        if current is None or run_id > int(current.get("id") or 0):
            latest[name] = run
    problems: list[str] = []
    for item in required:
        context = str(item["context"])
        expected_app = int(item["app_id"])
        run = latest.get(context)
        if run is None:
            problems.append(f"{context}: no check run on the tag commit")
            continue
        app = run.get("app") if isinstance(run.get("app"), dict) else {}
        if app.get("id") != expected_app:
            problems.append(
                f"{context}: app.id {app.get('id')!r} is not {expected_app}"
            )
        if str(run.get("status")) != "completed":
            problems.append(f"{context}: status is {run.get('status')!r}")
        if str(run.get("conclusion")) != "success":
            problems.append(f"{context}: conclusion is {run.get('conclusion')!r}")
    if problems:
        raise ReleaseGateError("; ".join(problems))
    return latest


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def fetch_check_runs(repo: str, sha: str) -> list[dict[str, Any]]:
    result = subprocess.run(
        [
            "gh",
            "api",
            "--paginate",
            "--slurp",
            f"repos/{repo}/commits/{sha}/check-runs?per_page=100",
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    pages = json.loads(result.stdout)
    if isinstance(pages, dict):
        pages = [pages]
    runs: list[dict[str, Any]] = []
    for page in pages:
        if isinstance(page, dict):
            runs.extend(page.get("check_runs") or [])
    return runs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a release tag against main, its version, and required checks."
    )
    parser.add_argument("--tag", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument(
        "--required-checks",
        type=Path,
        default=Path(".github/required-checks.json"),
    )
    parser.add_argument("--pyproject", type=Path, default=Path("pyproject.toml"))
    args = parser.parse_args(argv)
    try:
        branch, required = load_required_checks(args.required_checks)
        version = verify_version(args.tag, args.pyproject)
        tag_commit = _git("rev-parse", "--verify", f"refs/tags/{args.tag}^{{commit}}").stdout.strip()
        head = _git("rev-parse", "HEAD").stdout.strip()
        if head != tag_commit:
            raise ReleaseGateError("checked-out HEAD is not the release tag commit")
        main_commit = _git(
            "rev-parse", "--verify", f"origin/{branch}^{{commit}}"
        ).stdout.strip()
        ancestor = _git(
            "merge-base", "--is-ancestor", tag_commit, main_commit, check=False
        )
        if ancestor.returncode != 0:
            raise ReleaseGateError(f"tag commit is not an ancestor of origin/{branch}")
        runs = fetch_check_runs(args.repo, tag_commit)
        validate_required_checks(required, runs)
    except (ReleaseGateError, OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"release gate failed: {exc}", file=sys.stderr)
        return 1
    print(f"release gate passed: {args.tag} at {tag_commit} (version {version})")
    output = {
        "tag": args.tag,
        "sha": tag_commit,
        "version": version,
    }
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with Path(output_path).open("a", encoding="utf-8") as handle:
            for key, value in output.items():
                handle.write(f"{key}={value}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
