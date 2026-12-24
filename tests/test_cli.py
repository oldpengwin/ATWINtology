from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def run_cli(home: Path, *args: str):
    env = os.environ.copy()
    env.update(
        {
            "ATWINTOLOGY_HOME": str(home),
            "ATWINTOLOGY_EMBED_PROVIDER": "hash",
            "ATWINTOLOGY_HASH_DIM": "64",
            "ATWINTOLOGY_LLM_PROVIDER": "none",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return subprocess.run(
        [sys.executable, "-m", "atwintology", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
    )


def test_help_and_init(tmp_path):
    result = run_cli(tmp_path, "--help")
    assert result.returncode == 0
    assert "atwintology" in result.stdout
    result = run_cli(tmp_path, "init", "--owner", "alice", "--json")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["owner"] == "alice"
    assert payload["lexicons"][0]["id"] == "human:alice"


def test_ontology_and_approval_commands(tmp_path):
    assert run_cli(tmp_path, "init", "--owner", "alice").returncode == 0
    human = run_cli(
        tmp_path,
        "define",
        "safe",
        "covered by tests and reversible",
        "--owner",
        "alice",
        "--json",
    )
    assert human.returncode == 0, human.stderr
    human_payload = json.loads(human.stdout)
    assert "approval" not in human_payload
    agent = run_cli(
        tmp_path,
        "define",
        "safe",
        "reversible only",
        "--owner",
        "alice",
        "--scope",
        "agent",
        "--model",
        "atlas",
        "--json",
    )
    assert agent.returncode == 0, agent.stderr
    agent_payload = json.loads(agent.stdout)
    assert "approval" not in agent_payload

    result = run_cli(tmp_path, "ontology", "describe", "--owner", "alice", "--json")
    assert result.returncode == 0, result.stderr
    described = json.loads(result.stdout)
    assert any(item["label"] == "Sense" for item in described["classes"])

    result = run_cli(tmp_path, "ontology", "validate", "--owner", "alice", "--json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["conforms"] is True
    assert report["owl"]["consistent"] is True

    result = run_cli(tmp_path, "ontology", "query", "--owner", "alice", "--query", "ASK { ?s a atw:Sense }")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["boolean"] is True

    target = tmp_path / "export.ttl"
    result = run_cli(
        tmp_path,
        "ontology",
        "export",
        "--owner",
        "alice",
        "--format",
        "turtle",
        "--output",
        str(target),
    )
    assert result.returncode == 0, result.stderr
    assert "@prefix atw:" in target.read_text(encoding="utf-8")

    result = run_cli(tmp_path, "ontology", "mappings")
    assert result.returncode == 0, result.stderr
    assert "rr:TriplesMap" in result.stdout

    result = run_cli(
        tmp_path,
        "approve",
        "--owner",
        "alice",
        "--sense-id",
        str(agent_payload["sense_id"]),
        "--note",
        "the agent's narrower meaning is governed",
        "--json",
    )
    assert result.returncode == 0, result.stderr
    approved = json.loads(result.stdout)
    assert approved["approved"] is True

    result = run_cli(tmp_path, "approvals", "--owner", "alice", "--json")
    assert result.returncode == 0, result.stderr
    history = json.loads(result.stdout)
    assert any(
        row["decision"] == "approve" and row["sense_id"] == agent_payload["sense_id"]
        for row in history
    )

    result = run_cli(
        tmp_path,
        "withdraw",
        "--owner",
        "alice",
        "--sense-id",
        str(agent_payload["sense_id"]),
        "--json",
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["withdrawn"] is True


def test_ingest_look_search_and_define(tmp_path):
    assert run_cli(tmp_path, "init", "--owner", "alice").returncode == 0
    result = run_cli(
        tmp_path,
        "ingest",
        "--owner",
        "alice",
        "--text",
        "The rigorous review is useful.",
        "--definition",
        "rigorous=thorough",
        "--json",
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["observation_id"] == 1
    result = run_cli(tmp_path, "look", "rigorous", "--owner", "alice", "--json")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["senses"][0]["definition"] == "thorough"
    result = run_cli(tmp_path, "search", "thorough", "--owner", "alice", "--json")
    assert result.returncode == 0
    assert json.loads(result.stdout)["items"]
    result = run_cli(
        tmp_path,
        "define",
        "rigorous",
        "thorough and verifiable",
        "--owner",
        "alice",
        "--mode",
        "update",
        "--json",
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["changed"] is True
    result = run_cli(tmp_path, "bogus")
    assert result.returncode != 0


def test_credentials_are_created_through_the_cli(tmp_path):
    run_cli(tmp_path, "init", "--owner", "alice")
    result = run_cli(
        tmp_path,
        "token",
        "create",
        "--owner",
        "alice",
        "--model",
        "atlas-4b",
        "--label",
        "test",
        "--json",
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["token"].startswith("atl_a_")
    assert payload["model"] == "atlas-4b"
    result = run_cli(tmp_path, "token", "list", "--owner", "alice", "--json")
    assert result.returncode == 0
    credentials = json.loads(result.stdout)["credentials"]
    assert credentials[0]["token_prefix"] == payload["token"][:12]


def test_cli_taxonomy_handoff_and_context(tmp_path):
    assert run_cli(tmp_path, "init", "--owner", "alice").returncode == 0
    assert run_cli(
        tmp_path, "define", "dolphin", "an aquatic mammal", "--owner", "alice"
    ).returncode == 0
    assert run_cli(
        tmp_path, "define", "fish", "an aquatic animal", "--owner", "alice"
    ).returncode == 0
    assert run_cli(
        tmp_path, "taxonomy", "add", "Animal", "--owner", "alice"
    ).returncode == 0
    assert run_cli(
        tmp_path,
        "taxonomy",
        "add",
        "Mammal",
        "--owner",
        "alice",
        "--parent",
        "Animal",
    ).returncode == 0
    assigned = run_cli(
        tmp_path,
        "taxonomy",
        "assign",
        "--owner",
        "alice",
        "--term",
        "dolphin",
        "--class",
        "Mammal",
        "--json",
    )
    assert assigned.returncode == 0, assigned.stderr
    assert json.loads(assigned.stdout)["class"] == "Mammal"

    state = tmp_path / "handoff.json"
    state.write_text(
        json.dumps({"task": "continue the taxonomy", "next": ["whale"]}),
        encoding="utf-8-sig",
    )
    stored = run_cli(
        tmp_path,
        "handoff",
        "--owner",
        "alice",
        "--file",
        str(state),
        "--json",
    )
    assert stored.returncode == 0, stored.stderr
    assert json.loads(stored.stdout)["state_bytes"] > 0
    resumed = run_cli(
        tmp_path,
        "resume",
        "--owner",
        "alice",
        "--scope",
        "collated",
        "--context",
        "--term-limit",
        "10",
    )
    assert resumed.returncode == 0, resumed.stderr
    assert "Latest handoff state" in resumed.stdout
    assert "continue the taxonomy" in resumed.stdout
    assert "dolphin: an aquatic mammal (current)" in resumed.stdout
    assert "Animal > Mammal" in resumed.stdout


def test_demo_and_translation(tmp_path):
    result = run_cli(tmp_path, "demo", "--owner", "demo", "--json")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["observations"] >= 40
    assert payload["synthetic"] is True
    result = run_cli(tmp_path, "translate", "--from", "demo", "--to", "demo-peer", "--text", "Use gabagoo.", "--json")
    assert result.returncode == 0, result.stderr
    translated = json.loads(result.stdout)
    assert translated["output"].lower().startswith("use blorp")


def test_async_cli_ingest_is_drained_by_worker_once(tmp_path):
    assert run_cli(tmp_path, "init", "--owner", "alice").returncode == 0
    result = run_cli(
        tmp_path,
        "ingest",
        "--owner",
        "alice",
        "--text",
        "The rigorous review is useful.",
        "--definition",
        "rigorous=thorough",
        "--async",
        "--request-key",
        "cli-turn-1",
        "--json",
    )
    assert result.returncode == 0, result.stderr
    queued = json.loads(result.stdout)
    assert queued["status"] == "pending"
    result = run_cli(tmp_path, "worker", "--once", "--json")
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["done"] == 1
    result = run_cli(tmp_path, "look", "rigorous", "--owner", "alice", "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["senses"][0]["definition"] == "thorough"
    result = run_cli(
        tmp_path,
        "ingest",
        "--owner",
        "alice",
        "--text",
        "The rigorous review is useful.",
        "--definition",
        "rigorous=thorough",
        "--async",
        "--request-key",
        "cli-turn-1",
        "--json",
    )
    assert json.loads(result.stdout)["deduplicated"] is True


def test_cli_file_async_uses_per_item_idempotency_keys(tmp_path):
    assert run_cli(tmp_path, "init", "--owner", "alice").returncode == 0
    batch = tmp_path / "batch.json"
    batch.write_text(
        json.dumps(
            [
                {"text": "The lantern is bright.", "request_id": "file-1"},
                {"text": "The trace is short.", "request_id": "file-2"},
            ]
        ),
        encoding="utf-8",
    )
    first = run_cli(
        tmp_path,
        "ingest",
        "--owner",
        "alice",
        "--file",
        str(batch),
        "--async",
        "--json",
    )
    assert first.returncode == 0, first.stderr
    assert json.loads(first.stdout)["results"][0]["status"] == "pending"
    second = run_cli(
        tmp_path,
        "ingest",
        "--owner",
        "alice",
        "--file",
        str(batch),
        "--async",
        "--json",
    )
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout)["results"][0]["deduplicated"] is True
    assert json.loads(second.stdout)["results"][1]["deduplicated"] is True


def test_lead_updates_harvest_and_workspace_commands(tmp_path):
    assert run_cli(tmp_path, "init", "--owner", "alice").returncode == 0
    assert run_cli(
        tmp_path,
        "define",
        "auth_flow",
        "login handshake",
        "--owner",
        "alice",
    ).returncode == 0
    lead = run_cli(
        tmp_path, "lead", "--owner", "alice", "--model", "architect", "--json"
    )
    assert lead.returncode == 0, lead.stderr
    assert json.loads(lead.stdout)["lead_model"] == "architect"
    updates = run_cli(tmp_path, "updates", "--owner", "alice", "--context")
    assert updates.returncode == 0, updates.stderr
    assert "auth_flow" in updates.stdout
    dry = run_cli(
        tmp_path,
        "harvest",
        "--owner",
        "alice",
        "--scope",
        "agent",
        "--model",
        "atlas",
        "--text",
        "Use gabagoo to clear the backlog.",
        "--dry-run",
        "--json",
    )
    assert dry.returncode == 0, dry.stderr
    assert json.loads(dry.stdout)["dry_run"] is True
    workspaces = run_cli(tmp_path, "workspace", "list", "--json")
    assert workspaces.returncode == 0, workspaces.stderr
    assert json.loads(workspaces.stdout)["workspaces"][0]["workspace"] == "main"


def test_doctor_is_honest_about_providers(tmp_path):
    result = run_cli(tmp_path, "doctor", "--json")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["checks"]["web_ui"] is True
    assert payload["checks"]["agent_skill"] is True
    assert payload["status"]["models"]["embedding"]["provider"] == "hash"
