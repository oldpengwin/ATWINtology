from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from atwintology import installer
from atwintology.errors import ValidationError

ROOT = Path(__file__).resolve().parents[1]


class InstallContext:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "home"
        self.project = root / "project"
        self.app_home = root / "app"
        self.empty_path = root / "empty-bin"
        for path in (
            self.home,
            self.project,
            self.empty_path,
            self.home / ".cursor",
            self.home / ".codex",
            self.home / ".config" / "opencode",
            self.home / ".config" / "opencode" / "opencode.jsonc",
        ):
            if path.suffix:
                path.write_text(self._opencode_source(), encoding="utf-8")
            else:
                path.mkdir(parents=True, exist_ok=True)
        (self.home / ".claude.json").write_text(
            json.dumps(
                {
                    "theme": "dark",
                    "mcpServers": {"other": {"command": "other-claude"}},
                }
            ),
            encoding="utf-8",
        )
        (self.home / ".cursor" / "mcp.json").write_text(
            json.dumps({"mcpServers": {"other": {"command": "other-cursor"}}}),
            encoding="utf-8",
        )
        (self.home / ".codex" / "config.toml").write_text(
            "# keep the model comment\n"
            'model = "gpt-5"\n'
            "[mcp_servers.other]\n"
            'command = "other-codex"\n',
            encoding="utf-8",
        )

    @staticmethod
    def _opencode_source() -> str:
        return (
            "{\n"
            "  // keep the project comment\n"
            '  "mcp": {\n'
            '    "servers": {\n'
            '      "other": { "type": "local", "command": ["other-opencode"] }, // keep\n'
            "    },\n"
            "  },\n"
            "}\n"
        )

    def env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.update(
            {
                "ATWINTOLOGY_HOME": str(self.app_home),
                "ATWINTOLOGY_EMBED_PROVIDER": "hash",
                "ATWINTOLOGY_HASH_DIM": "64",
                "ATWINTOLOGY_LLM_PROVIDER": "none",
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "XDG_CONFIG_HOME": str(self.home / ".config"),
                "CODEX_HOME": str(self.home / ".codex"),
                "PATH": str(self.empty_path),
                "PYTHONIOENCODING": "utf-8",
            }
        )
        env.pop("CLAUDE_CONFIG_DIR", None)
        return env

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "atwintology", *args],
            cwd=self.project,
            env=self.env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )

    def install(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self.run("install", *args)


@pytest.fixture
def context(tmp_path: Path) -> InstallContext:
    return InstallContext(tmp_path)


def _configs(context: InstallContext) -> tuple[dict, dict, str, str]:
    claude = json.loads((context.home / ".claude.json").read_text(encoding="utf-8"))
    cursor = json.loads((context.home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    codex = (context.home / ".codex" / "config.toml").read_text(encoding="utf-8")
    opencode = (
        context.home / ".config" / "opencode" / "opencode.jsonc"
    ).read_text(encoding="utf-8")
    return claude, cursor, codex, opencode


def _state(context: InstallContext) -> dict:
    files = sorted((context.app_home / "install").glob("*.json"))
    assert len(files) == 1
    return json.loads(files[0].read_text(encoding="utf-8"))


def _credentials(context: InstallContext, owner: str = "alice") -> list[dict]:
    result = context.run("token", "list", "--owner", owner, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["credentials"]


def test_install_detects_all_clients_and_writes_one_token(context: InstallContext) -> None:
    result = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert {client["id"] for client in payload["clients"]} == {
        "claude",
        "cursor",
        "codex",
        "opencode",
    }
    assert all(client["changed"] for client in payload["clients"])
    assert payload["mode"] == "write"
    assert {rule["client"] for rule in payload["rules"]} == {
        "claude",
        "cursor",
        "codex",
    }
    assert payload["token"]["created"] is True
    assert result.stdout.count("atl_") == 0
    assert "atl_" not in result.stderr

    state = _state(context)
    token = state["token"]
    assert token.startswith("atl_a_")
    assert state["owner"] == "alice"
    assert state["model"] == "test-model"
    assert payload["token"]["id"] == state["credential_id"]

    claude, cursor, codex, opencode = _configs(context)
    assert claude["theme"] == "dark"
    assert claude["mcpServers"]["other"]["command"] == "other-claude"
    for entry in (
        claude["mcpServers"]["atwintology"],
        cursor["mcpServers"]["atwintology"],
    ):
        assert entry["command"] == payload["command"]
        args = entry["args"]
        assert "--owner" in args and "alice" in args
        assert args[args.index("--scope") + 1] == "agent"
        assert "--write" in args
        assert args[args.index("--client-id") + 1] in {"claude-code", "cursor"}
        assert "--detect-workspace" in args
        assert entry["env"]["ATWINTOLOGY_MCP_TOKEN"] == token
    assert "--write" in codex
    assert "other-codex" in codex
    assert "# keep the model comment" in codex
    assert "// keep the project comment" in opencode
    assert '"other"' in opencode
    assert token in opencode
    assert installer._parse_jsonc(opencode)
    assert payload["backup"] is not None
    backup = Path(payload["backup"])
    assert backup.is_dir()
    assert (backup / "claude-.claude.json").exists()

    skill = Path(payload["skill"]["path"])
    assert skill.read_text(encoding="utf-8") == (
        ROOT / "src" / "atwintology" / "agent_skill.md"
    ).read_text(encoding="utf-8")
    claude_rule = (context.project / "CLAUDE.md").read_text(encoding="utf-8")
    assert installer.RULE_BEGIN in claude_rule
    assert "atwin_act" in claude_rule
    assert "agent-to-agent" in claude_rule
    agents_rule = (context.project / "AGENTS.md").read_text(encoding="utf-8")
    assert "atwin_resume" in agents_rule
    assert "atwintology:begin" in agents_rule
    cursor_rule = (context.project / ".cursor" / "rules" / "atwintology.mdc").read_text(
        encoding="utf-8"
    )
    assert cursor_rule.startswith("---\n")
    assert "alwaysApply: true" in cursor_rule
    assert "atwin_act" in cursor_rule
    assert len(_credentials(context)) == 1
    if os.name != "nt":
        assert stat.S_IMODE((context.home / ".claude.json").stat().st_mode) == 0o600
        assert stat.S_IMODE(skill.stat().st_mode) == 0o644


def test_install_merges_the_rule_without_replacing_project_instructions(
    context: InstallContext,
) -> None:
    (context.project / "CLAUDE.md").write_text(
        "# Project rules\n\nKeep this instruction.\n", encoding="utf-8"
    )
    (context.project / "AGENTS.md").write_text(
        "# Team rules\n\nKeep this too.\n", encoding="utf-8"
    )
    result = context.install(
        "--owner",
        "alice",
        "--model",
        "test-model",
        "--client",
        "claude",
        "--client",
        "codex",
        "--json",
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert {rule["client"] for rule in payload["rules"]} == {"claude", "codex"}
    claude = (context.project / "CLAUDE.md").read_text(encoding="utf-8")
    assert claude.startswith("# Project rules")
    assert "Keep this instruction." in claude
    assert claude.count(installer.RULE_BEGIN) == 1
    agents = (context.project / "AGENTS.md").read_text(encoding="utf-8")
    assert agents.startswith("# Team rules")
    assert "Keep this too." in agents
    assert agents.count(installer.RULE_BEGIN) == 1
    assert not (context.project / ".cursor" / "rules" / "atwintology.mdc").exists()

    again = context.install(
        "--owner",
        "alice",
        "--model",
        "test-model",
        "--client",
        "claude",
        "--client",
        "codex",
        "--json",
    )
    assert again.returncode == 0, again.stderr
    assert all(not rule["changed"] for rule in json.loads(again.stdout)["rules"])


def test_install_is_idempotent_and_read_only_is_explicit(context: InstallContext) -> None:
    first = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert first.returncode == 0, first.stderr
    second = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert second.returncode == 0, second.stderr
    second_payload = json.loads(second.stdout)
    assert second_payload["token"]["reused"] is True
    assert second_payload["token"]["created"] is False
    assert all(not client["changed"] for client in second_payload["clients"])
    assert second_payload["skill"]["changed"] is False
    assert all(not rule["changed"] for rule in second_payload["rules"])
    assert second_payload["backup"] is None
    assert len(_credentials(context)) == 1

    read_only = context.install(
        "--owner", "alice", "--model", "test-model", "--read-only", "--json"
    )
    assert read_only.returncode == 0, read_only.stderr
    read_only_payload = json.loads(read_only.stdout)
    assert read_only_payload["mode"] == "read-only"
    assert read_only_payload["token"]["reused"] is True
    assert all(client["changed"] for client in read_only_payload["clients"])
    claude, cursor, codex, opencode = _configs(context)
    for entry in (
        claude["mcpServers"]["atwintology"],
        cursor["mcpServers"]["atwintology"],
    ):
        assert "--write" not in entry["args"]
        assert entry["args"][entry["args"].index("--scope") + 1] == "collated"
    assert "--write" not in codex
    assert "--write" not in opencode
    assert all(rule["changed"] for rule in read_only_payload["rules"])
    read_only_rule = (context.project / "CLAUDE.md").read_text(encoding="utf-8")
    assert "ATWINtology (read-only)" in read_only_rule
    assert "Do not call `atwin_define`" in read_only_rule
    assert "the call would fail" in read_only_rule
    assert len(_credentials(context)) == 1


def test_rule_merge_refuses_malformed_markers() -> None:
    begin = installer.RULE_BEGIN
    end = installer.RULE_END
    for existing in (
        f"# Project\n\n{begin}\nold\n",
        f"# Project\n\n{end}\n{begin}\n",
        f"# Project\n\n{begin}\nold\n{end}\n{begin}\nnew\n{end}\n",
    ):
        with pytest.raises(ValidationError):
            installer.merge_marked_rule(existing, "new rule", "CLAUDE.md")


def test_rule_goes_to_project_root_not_the_skill_target(context: InstallContext) -> None:
    skills = context.project / "skills"
    skills.mkdir()
    result = context.install(
        "--owner",
        "alice",
        "--model",
        "test-model",
        "--client",
        "claude",
        "--skill-target",
        str(skills),
        "--json",
    )
    assert result.returncode == 0, result.stderr
    assert (context.project / "CLAUDE.md").exists()
    assert not (skills / "CLAUDE.md").exists()
    assert (skills / "atwintology" / "SKILL.md").exists()


def test_install_dry_run_does_nothing(context: InstallContext) -> None:
    before = {
        path: path.read_text(encoding="utf-8")
        for path in (
            context.home / ".claude.json",
            context.home / ".cursor" / "mcp.json",
            context.home / ".codex" / "config.toml",
            context.home / ".config" / "opencode" / "opencode.jsonc",
        )
    }
    result = context.install(
        "--owner", "alice", "--model", "test-model", "--dry-run", "--json"
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["dry_run"] is True
    assert payload["token"]["would_create"] is True
    assert payload["token"]["created"] is False
    assert payload["skill"]["changed"] is True
    assert payload["backup"] is None
    for path, expected in before.items():
        assert path.read_text(encoding="utf-8") == expected
    assert not (context.project / "atwintology" / "SKILL.md").exists()
    assert not (context.project / "CLAUDE.md").exists()
    assert not (context.project / "AGENTS.md").exists()
    assert not (context.project / ".cursor" / "rules" / "atwintology.mdc").exists()
    assert not (context.app_home / "lexicon.db").exists()
    assert not (context.app_home / "install").exists()


def test_install_requires_a_model(context: InstallContext) -> None:
    result = context.install("--owner", "alice")
    assert result.returncode == 2
    assert "--model" in result.stderr
    assert "atwintology install --owner alex --model claude-sonnet" in result.stderr
    assert not (context.project / "atwintology" / "SKILL.md").exists()


def test_install_reports_no_clients(context: InstallContext) -> None:
    for path in (
        context.home / ".claude.json",
        context.home / ".cursor",
        context.home / ".codex",
        context.home / ".config" / "opencode",
    ):
        if path.is_dir():
            shutil_rmtree(path)
        elif path.exists():
            path.unlink()
    result = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert result.returncode == 2
    assert "No supported MCP client" in result.stderr
    assert not (context.project / "atwintology" / "SKILL.md").exists()
    assert not (context.app_home / "lexicon.db").exists()


def test_invalid_config_stops_before_any_mutation(context: InstallContext) -> None:
    (context.home / ".claude.json").write_text("{not json", encoding="utf-8")
    before = {
        context.home / ".cursor" / "mcp.json",
        context.home / ".codex" / "config.toml",
        context.home / ".config" / "opencode" / "opencode.jsonc",
    }
    originals = {path: path.read_text(encoding="utf-8") for path in before}
    result = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert result.returncode == 2
    for path in before:
        assert path.read_text(encoding="utf-8") == originals[path]
    assert not (context.project / "atwintology" / "SKILL.md").exists()
    assert not (context.app_home / "lexicon.db").exists()
    assert not (context.app_home / "install").exists()


def test_invalid_codex_config_stops_before_any_mutation(context: InstallContext) -> None:
    (context.home / ".codex" / "config.toml").write_text(
        "[mcp_servers.atwintology\n", encoding="utf-8"
    )
    before = {
        path: path.read_text(encoding="utf-8")
        for path in (
            context.home / ".claude.json",
            context.home / ".cursor" / "mcp.json",
            context.home / ".config" / "opencode" / "opencode.jsonc",
        )
    }
    result = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert result.returncode == 2
    for path, original in before.items():
        assert path.read_text(encoding="utf-8") == original
    assert not (context.project / "atwintology" / "SKILL.md").exists()
    assert not (context.app_home / "lexicon.db").exists()
    assert not (context.app_home / "install").exists()


def test_client_filter_only_touches_the_requested_client(context: InstallContext) -> None:
    before = {
        context.home / ".cursor" / "mcp.json": (
            context.home / ".cursor" / "mcp.json"
        ).read_text(encoding="utf-8"),
        context.home / ".codex" / "config.toml": (
            context.home / ".codex" / "config.toml"
        ).read_text(encoding="utf-8"),
        context.home / ".config" / "opencode" / "opencode.jsonc": (
            context.home / ".config" / "opencode" / "opencode.jsonc"
        ).read_text(encoding="utf-8"),
    }
    result = context.install(
        "--owner", "alice",
        "--model", "test-model",
        "--client", "claude",
        "--json",
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert [client["id"] for client in payload["clients"]] == ["claude"]
    for path, original in before.items():
        assert path.read_text(encoding="utf-8") == original
    claude = json.loads((context.home / ".claude.json").read_text(encoding="utf-8"))
    assert "atwintology" in claude["mcpServers"]


def test_rotate_token_replaces_the_saved_token(context: InstallContext) -> None:
    first = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert first.returncode == 0, first.stderr
    old_token = _state(context)["token"]
    rotated = context.install(
        "--owner", "alice", "--model", "test-model", "--rotate-token", "--json"
    )
    assert rotated.returncode == 0, rotated.stderr
    payload = json.loads(rotated.stdout)
    assert payload["token"]["created"] is True
    new_token = _state(context)["token"]
    assert new_token != old_token
    assert len(_credentials(context)) == 2
    claude = json.loads((context.home / ".claude.json").read_text(encoding="utf-8"))
    assert claude["mcpServers"]["atwintology"]["env"]["ATWINTOLOGY_MCP_TOKEN"] == new_token


def test_revoked_saved_token_is_replaced(context: InstallContext) -> None:
    first = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert first.returncode == 0, first.stderr
    first_payload = json.loads(first.stdout)
    old_token = _state(context)["token"]
    revoked = context.run("token", "revoke", first_payload["token"]["id"], "--json")
    assert revoked.returncode == 0, revoked.stderr

    second = context.install("--owner", "alice", "--model", "test-model", "--json")
    assert second.returncode == 0, second.stderr
    second_payload = json.loads(second.stdout)
    assert second_payload["token"]["created"] is True
    assert second_payload["token"]["reused"] is False
    assert second_payload["token"]["id"] != first_payload["token"]["id"]
    assert _state(context)["token"] != old_token
    assert len(_credentials(context)) == 2


def test_commands_are_enough_to_detect_a_client(tmp_path: Path) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    specs = installer.detect_clients(
        env={},
        home=home,
        project=project,
        which=lambda name: f"/fake/bin/{name}",
    )
    assert [spec.key for spec in specs if spec.detected] == [
        "claude",
        "cursor",
        "codex",
        "opencode",
    ]


def test_setup_alias_works(context: InstallContext) -> None:
    result = context.run(
        "setup", "--owner", "alice", "--model", "test-model", "--dry-run", "--json"
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["dry_run"] is True


def test_codex_patch_replaces_tables_and_preserves_neighbours() -> None:
    original = (
        "# top\n"
        'model = "gpt-5"\n'
        "[mcp_servers.atwintology]\n"
        'command = "old"\n'
        "[mcp_servers.atwintology.env]\n"
        'OLD = "1"\n'
        "[mcp_servers.other]\n"
        'command = "other"\n'
    )
    result = installer.patch_codex_toml(
        original,
        "atwintology-mcp",
        ["--owner", "alice", "--scope", "collated", "--model", "test-model"],
        "token",
    )
    assert "# top" in result
    assert "old" not in result
    assert 'OLD = "1"' not in result
    assert "[mcp_servers.other]" in result
    assert result.count("[mcp_servers.atwintology]") == 1
    assert result.count("[mcp_servers.atwintology.env]") == 0


def test_opencode_patch_handles_empty_and_missing_objects() -> None:
    entry = {"type": "local", "command": ["atwintology-mcp"], "environment": {}}
    empty = installer.patch_opencode_jsonc("{}\n", entry)
    parsed_empty = installer._parse_jsonc(empty)
    assert parsed_empty.kind == "object"
    assert empty.strip().startswith("{")
    no_servers = installer.patch_opencode_jsonc(
        '{\n  "mcp": {\n    // keep\n  },\n}\n', entry
    )
    assert "// keep" in no_servers
    assert "servers" in no_servers
    assert installer._parse_jsonc(no_servers)


def shutil_rmtree(path: Path) -> None:
    import shutil

    shutil.rmtree(path)
