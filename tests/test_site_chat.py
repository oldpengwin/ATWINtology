from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


def _load_builder():
    path = ROOT / "scripts" / "build_site_knowledge.py"
    spec = importlib.util.spec_from_file_location("atwin_site_knowledge", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_site_chat_assets_are_wired():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    css = (SITE / "atwin-companion.css").read_text(encoding="utf-8")
    script = (SITE / "atwin-llm.js").read_text(encoding="utf-8")
    companion = (SITE / "atwin-companion.js").read_text(encoding="utf-8")

    for asset in (
        "atwin-companion.css",
        "atwin-llm.js",
        "atwin-companion.js",
        'id="atwin-launcher"',
        'id="atwin-chat"',
        'id="atwin-input"',
        'aria-controls="atwin-chat"',
    ):
        assert asset in html
    assert "--atwin-eye: #80b7ba" in css
    assert 'pattern id="atwin-scan"' in html
    assert 'fill="#80b7ba"' in html
    assert "AtwinLLM" in script
    assert "AtwinLLM" in companion
    assert "api_key" not in script.lower()
    assert "bearer " not in script.lower()
    assert "Agent Setup" in html
    install_script = (SITE / "app.js").read_text(encoding="utf-8")
    assert "atwintology install --owner alex --model claude-opus" in install_script


def test_site_knowledge_is_current_and_has_faqs():
    payload = json.loads((SITE / "knowledge.json").read_text(encoding="utf-8"))
    built = _load_builder().build()
    assert payload == built
    titles = {chunk["title"] for chunk in payload["chunks"]}
    for title in (
        "What is ATWINtology?",
        "How do I install an agent?",
        "What are lanes?",
        "Do I need RDF?",
        "How does the 409 gate work?",
        "How does handoff work?",
        "Why do agents guess?",
    ):
        assert title in titles
    assert payload["suggestions"] == [
        "What is ATWINtology?",
        "What are lanes?",
        "Do I need RDF?",
        "How does the 409 gate work?",
        "How does handoff work?",
        "Why do agents guess?",
    ]
    assert all(chunk["text"].strip() for chunk in payload["chunks"])
    assert any(
        "Agent setup" in chunk["title"]
        and "atwintology install --owner alice --model claude-sonnet" in chunk["text"]
        for chunk in payload["chunks"]
    )
