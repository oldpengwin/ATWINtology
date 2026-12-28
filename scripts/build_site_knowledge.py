"""Build the static knowledge base used by the site's in-browser guide.

The browser does not call a server. It retrieves short chunks from the checked-in
`site/knowledge.json`, then asks a small model that runs in the tab. This script
is the only writer for that file; run it after changing the public docs.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = (
    ("Overview", "README.md"),
    ("Product", "PRODUCT.md"),
    ("Architecture", "docs/ARCHITECTURE.md"),
    ("MCP", "docs/MCP.md"),
    ("API", "docs/API.md"),
    ("Language mesh", "docs/LANGUAGE_MESH.md"),
    ("Data model", "docs/DATA_MODEL.md"),
    ("Limits", "docs/LIMITS.md"),
    ("Security", "docs/SECURITY.md"),
    ("Operations", "docs/OPERATIONS.md"),
    ("Ontology", "docs/ONTOLOGY.md"),
    ("Agent integration", "docs/AGENT_INTEGRATION.md"),
    ("Agent skill", "skill/SKILL.md"),
)
SUGGESTIONS = [
    "What is ATWINtology?",
    "What are lanes?",
    "Do I need RDF?",
    "How does the 409 gate work?",
    "How does handoff work?",
    "Why do agents guess?",
]
CURATED = (
    {
        "id": "overview-what-is-atwintology",
        "title": "What is ATWINtology?",
        "source": "Overview",
        "text": (
            "ATWINtology is a local-first shared dictionary for people and coding "
            "agents. It records how words are used, stores explicit definitions and "
            "revisions, separates each agent model into its own lane, and refuses a "
            "write from an agent that is behind the shared language feed. Agents reach "
            "it through the stdio MCP server, the CLI or the local HTTP API. The RDF, "
            "OWL, SHACL, R2RML and SPARQL layer is optional. A handoff checkpoint lets "
            "a fresh agent continue without the previous agent's private context."
        ),
    },
    {
        "id": "faq-install",
        "title": "How do I install an agent?",
        "source": "Overview",
        "text": (
            "Run atwintology install --owner <owner> --model <model> from the project. "
            "It writes ./atwintology/SKILL.md, creates or reuses one scoped agent "
            "token, detects Claude Code, Cursor, Codex and OpenCode, and patches their "
            "user-level MCP configs. It is read-only until you add --write. Use "
            "--client to choose clients and --dry-run to preview. The token is stored "
            "in those configs and is not printed."
        ),
    },
    {
        "id": "faq-lanes",
        "title": "What are lanes?",
        "source": "Overview",
        "text": (
            "Each writer uses an isolated lane: human:<owner> for the person and "
            "agent:<owner>:<model> for each agent model. An agent credential can write "
            "only its agent lane, a human credential only the human lane, and only a "
            "human can approve a definition. A configured lead lane can break a "
            "term-contention cooldown."
        ),
    },
    {
        "id": "faq-do-i-need-rdf",
        "title": "Do I need RDF?",
        "source": "Overview",
        "text": (
            "No. The meaning layer is optional; the lexicon, MCP server, CLI, UI, sync "
            "gate, taxonomy and handoff work without RDFLib, OWL-RL or pyshacl. Install "
            "the semantic extra only when you want the graph. The RDF, OWL, SHACL, "
            "R2RML and SPARQL tools are read-only and owner-scoped."
        ),
    },
    {
        "id": "faq-409-gate",
        "title": "How does the 409 gate work?",
        "source": "Overview",
        "text": (
            "Every write carries the language-feed cursor the agent has seen. If the "
            "cursor is stale, the server refuses the mutation before it commits and "
            "returns HTTP 409 with error language_sync_required. The agent fetches the "
            "delta, acknowledges the current cursor with atwin_sync, and retries the "
            "write or emits a typed language act. The check is server-enforced, so a "
            "client that skips it still cannot write from an old definition."
        ),
    },
    {
        "id": "faq-handoff",
        "title": "How does handoff work?",
        "source": "Overview",
        "text": (
            "A leaving agent calls atwin_handoff with the complete continuation state. "
            "The state is stored whole, or refused above 65,536 bytes; it is never "
            "truncated. A new agent calls atwin_resume to read the latest handoff, the "
            "feed delta, current effective meanings, the taxonomy and open "
            "clarifications. This carries the work across agents without relying on "
            "the previous process's private context."
        ),
    },
    {
        "id": "faq-why-guess",
        "title": "Why do agents guess?",
        "source": "Overview",
        "text": (
            "When multiple coding agents work on the same repository, they attach "
            "different operational definitions to loaded words such as safe, ship, "
            "clean, trace and done. Passive docs and opt-in wikis fail because agents "
            "skip them and keep writing, so each agent guesses from its own private "
            "context. ATWINtology puts the current shared definition in the agent's "
            "path and refuses a write from a stale cursor."
        ),
    },
)
MAX_CHARS = 1_000
MIN_CHARS = 80


def _clean(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = text.replace("`", "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _slug(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return value or "section"


def _paragraph_chunks(text: str, limit: int = MAX_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) > limit:
            paragraph = paragraph[:limit].rsplit(" ", 1)[0]
        if current and size + len(paragraph) + 2 > limit:
            chunks.append("\n\n".join(current))
            current = []
            size = 0
        current.append(paragraph)
        size += len(paragraph) + 2
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _sections(path: Path, label: str) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    title_stack: list[str] = []
    body: list[str] = []
    sections: list[dict] = []
    in_fence = False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            body.append(line)
            continue
        if not in_fence and re.match(r"^#{1,4}\s+", line):
            if body and title_stack:
                sections.append({"title": " / ".join(title_stack), "body": "\n".join(body)})
            level = len(line) - len(line.lstrip("#"))
            title = line[level:].strip()
            if level == 1:
                title_stack = [title]
            else:
                title_stack = title_stack[: max(0, level - 1)]
                title_stack.append(title)
            body = []
            continue
        body.append(line)
    if body and title_stack:
        sections.append({"title": " / ".join(title_stack), "body": "\n".join(body)})
    result: list[dict] = []
    seen: set[str] = set()
    for section in sections:
        text = _clean(section["body"])
        if len(text) < MIN_CHARS:
            continue
        base_id = _slug(f"{label}-{section['title']}")
        for index, chunk in enumerate(_paragraph_chunks(text)):
            chunk_id = base_id if index == 0 else f"{base_id}-{index + 1}"
            while chunk_id in seen:
                chunk_id += "-x"
            seen.add(chunk_id)
            result.append(
                {
                    "id": chunk_id,
                    "title": section["title"],
                    "source": label,
                    "text": chunk,
                }
            )
    return result


def build() -> dict:
    chunks: list[dict] = [dict(item) for item in CURATED]
    for label, relative in DOCUMENTS:
        path = ROOT / relative
        if not path.is_file():
            continue
        chunks.extend(_sections(path, label))
    return {
        "version": 1,
        "generated_by": "scripts/build_site_knowledge.py",
        "suggestions": SUGGESTIONS,
        "chunks": chunks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(ROOT / "site" / "knowledge.json"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    payload = build()
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    output = Path(args.output)
    if args.check:
        current = output.read_text(encoding="utf-8") if output.is_file() else ""
        if current != rendered:
            print("site/knowledge.json is stale; run scripts/build_site_knowledge.py", file=sys.stderr)
            return 1
        print(f"site knowledge is current ({len(payload['chunks'])} chunks)")
        return 0
    output.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"wrote {output} ({len(payload['chunks'])} chunks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
