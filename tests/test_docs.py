from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_required_project_documents_exist():
    required = [
        "README.md",
        "CONTRIBUTING.md",
        "PRODUCT.md",
        "DESIGN.md",
        "LICENSE",
        "docs/ARCHITECTURE.md",
        "docs/API.md",
        "docs/DATA_MODEL.md",
        "docs/ONTOLOGY.md",
        "docs/SECURITY.md",
        "docs/LIMITS.md",
        "docs/AGENT_INTEGRATION.md",
        "docs/assets/overview.png",
        "skill/SKILL.md",
        "benchmarks/README.md",
    ]
    for name in required:
        path = ROOT / name
        assert path.is_file(), f"missing {name}"
        assert path.stat().st_size > 0, f"empty {name}"


def test_readme_points_at_the_real_skill_and_screenshot():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "skill/SKILL.md" in readme
    assert "docs/assets/overview.png" in readme
    assert "python -m pytest -q" in readme
    assert "python tests/ui/run_smoke.py" in readme


def test_the_repository_skill_matches_the_installed_skill():
    package_skill = (ROOT / "src" / "atwintology" / "agent_skill.md").read_text(
        encoding="utf-8"
    )
    repository_skill = (ROOT / "skill" / "SKILL.md").read_text(encoding="utf-8")
    assert package_skill == repository_skill


def test_the_semantic_docs_keep_the_model_without_external_citations():
    paths = [
        ROOT / "README.md",
        ROOT / "PRODUCT.md",
        ROOT / "CHANGELOG.md",
        ROOT / "docs" / "ONTOLOGY.md",
        ROOT / "docs" / "ARCHITECTURE.md",
        ROOT / "site" / "index.html",
        ROOT / "src" / "atwintology" / "semantics.py",
        ROOT / "src" / "atwintology" / "ontology" / "atwintology.ttl",
    ]
    banned = (
        "Ristov",
        "Ontologies 101",
        "youtu.be",
        "context-ontology-accelerator",
        "ontologies-101.pdf",
        "AWS Context Ontology Accelerator",
        "source lineage",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for phrase in banned:
            assert phrase not in text, f"{phrase!r} remains in {path.name}"
    ontology = (ROOT / "docs" / "ONTOLOGY.md").read_text(encoding="utf-8")
    assert "Deliberate deviations" in ontology
    assert "five-part contract" in ontology


def test_architecture_does_not_overclaim_removed_features():
    text = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "server.py" not in text
    assert "any prior revision can be restored" not in text
    assert "No credentials are stored" not in text
    assert "two width increments, two height increments" not in text


def test_client_mcp_configs_are_valid_and_use_the_write_mode():
    import json

    paths = [
        "integrations/claude-code/mcp.json.example",
        "integrations/cursor/mcp.json.example",
        "integrations/claude-code/settings.json.example",
    ]
    for name in paths:
        json.loads((ROOT / name).read_text(encoding="utf-8"))
    for name in paths[:2]:
        config = json.loads((ROOT / name).read_text(encoding="utf-8"))
        entry = config["mcpServers"]["atwintology"]
        assert entry["command"] == "atwintology-mcp"
        assert "--write" in entry["args"]
        assert "--scope" in entry["args"]
        assert entry["args"][entry["args"].index("--scope") + 1] == "agent"
        assert "ATWINTOLOGY_MCP_TOKEN" in entry["env"]
    cursor_rule = (ROOT / "integrations" / "cursor" / "atwintology.mdc").read_text(
        encoding="utf-8"
    )
    assert "atwin_resume" in cursor_rule
    assert "atwin_sync" in cursor_rule
    assert "atwin_handoff" in cursor_rule
    skill = (ROOT / "src" / "atwintology" / "agent_skill.md").read_text(
        encoding="utf-8"
    )
    assert "MCP write mode" in skill
    assert "atwin_resume" in skill
    assert "atwin_handoff" in skill
    assert "atwin_classify" in skill


def test_codex_and_opencode_examples_use_the_same_write_contract():
    import json

    codex = (ROOT / "integrations" / "codex" / "config.toml.example").read_text(
        encoding="utf-8"
    )
    assert "[mcp_servers.atwintology]" in codex
    assert 'command = "atwintology-mcp"' in codex
    assert '"--write"' in codex
    assert "ATWINTOLOGY_MCP_TOKEN" in codex

    opencode = json.loads(
        (ROOT / "integrations" / "opencode" / "opencode.jsonc.example").read_text(
            encoding="utf-8"
        )
    )
    entry = opencode["mcp"]["servers"]["atwintology"]
    assert entry["type"] == "local"
    assert entry["command"][0] == "atwintology-mcp"
    assert "--write" in entry["command"]
    assert "ATWINTOLOGY_MCP_TOKEN" in entry["environment"]


def test_readme_documents_the_one_command_install():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "## Agent setup" in text
    assert "atwintology install --owner alice --model claude-sonnet" in text
    assert "atwintology setup" in text


def test_no_personal_profile_paths_in_shipped_documentation():
    pattern = re.compile(r"C:(?:\\|/)Users(?:\\|/)[^\\/\s]+", re.IGNORECASE)
    paths: list[Path] = []
    for folder in ("src", "docs", "skill", "benchmarks"):
        paths.extend(
            path
            for path in (ROOT / folder).rglob("*")
            if path.is_file() and path.suffix.lower() in {".md", ".py", ".html", ".js", ".css", ".toml", ".json"}
        )
    for name in ("README.md", "CONTRIBUTING.md", "PRODUCT.md", "DESIGN.md"):
        paths.append(ROOT / name)
    hits = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if pattern.search(text):
            hits.append(str(path.relative_to(ROOT)))
    assert not hits, f"personal path leaked into: {hits}"
