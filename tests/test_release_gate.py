from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11), reason="release gate uses tomllib"
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "release_gate.py"
REQUIRED = ROOT / ".github" / "required-checks.json"


def _gate():
    spec = importlib.util.spec_from_file_location("release_gate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _run(name: str, app_id: int = 15368, *, run_id: int = 1, status="completed", conclusion="success"):
    return {
        "id": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "app": {"id": app_id},
    }


def test_release_tag_is_a_versioned_tag():
    gate = _gate()
    assert gate.parse_tag("v0.1.2") == "0.1.2"
    assert gate.parse_tag("v1.2.3-rc.1") == "1.2.3-rc.1"
    for bad in ("main", "0.1.2", "v1", "v1.2", "v1.2.3.4"):
        with pytest.raises(gate.ReleaseGateError):
            gate.parse_tag(bad)


def test_tag_must_match_the_package_version(tmp_path):
    gate = _gate()
    project = tmp_path / "pyproject.toml"
    project.write_text('[project]\nversion = "0.1.2"\n', encoding="utf-8")
    assert gate.verify_version("v0.1.2", project) == "0.1.2"
    with pytest.raises(gate.ReleaseGateError):
        gate.verify_version("v0.1.3", project)


def test_required_checks_file_matches_the_branch_policy():
    gate = _gate()
    branch, checks = gate.load_required_checks(REQUIRED)
    assert branch == "main"
    contexts = {item["context"] for item in checks}
    assert {"python (3.10)", "python (3.11)", "python (3.12)", "python (3.13)"} <= contexts
    assert "core" in contexts
    assert "Analyze (python)" in contexts
    assert {item["app_id"] for item in checks} == {15368}


def test_required_checks_are_green_from_the_pinned_app():
    gate = _gate()
    required = [{"context": "python (3.11)", "app_id": 15368}]
    latest = gate.validate_required_checks(
        required, [_run("python (3.11)")]
    )
    assert latest["python (3.11)"]["conclusion"] == "success"


def test_required_check_missing_or_failed_is_rejected():
    gate = _gate()
    required = [{"context": "python (3.11)", "app_id": 15368}]
    with pytest.raises(gate.ReleaseGateError, match="no check run"):
        gate.validate_required_checks(required, [])
    with pytest.raises(gate.ReleaseGateError, match="conclusion"):
        gate.validate_required_checks(
            required, [_run("python (3.11)", conclusion="failure")]
        )
    with pytest.raises(gate.ReleaseGateError, match="status"):
        gate.validate_required_checks(
            required, [_run("python (3.11)", status="in_progress")]
        )


def test_required_check_from_a_different_app_is_rejected():
    gate = _gate()
    required = [{"context": "python (3.11)", "app_id": 15368}]
    with pytest.raises(gate.ReleaseGateError, match="app.id"):
        gate.validate_required_checks(
            required, [_run("python (3.11)", app_id=99999)]
        )


def test_latest_check_run_is_the_one_that_counts():
    gate = _gate()
    required = [{"context": "python (3.11)", "app_id": 15368}]
    runs = [
        _run("python (3.11)", run_id=1, conclusion="success"),
        _run("python (3.11)", run_id=2, conclusion="failure"),
    ]
    with pytest.raises(gate.ReleaseGateError, match="conclusion"):
        gate.validate_required_checks(required, runs)
