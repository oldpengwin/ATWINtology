"""One-command setup for the supported MCP clients.

The module owns client detection and the source-preserving config edits. The
CLI owns the token lifecycle, the skill file and the human/JSON report.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .errors import ValidationError

SERVER_NAME = "atwintology"
TOKEN_ENV = "ATWINTOLOGY_MCP_TOKEN"
CLIENT_KEYS = ("claude", "cursor", "codex", "opencode")
CLIENT_LABELS = {
    "claude": "Claude Code",
    "cursor": "Cursor",
    "codex": "Codex",
    "opencode": "OpenCode",
}
CLIENT_IDS = {
    "claude": "claude-code",
    "cursor": "cursor",
    "codex": "codex",
    "opencode": "opencode",
}
CLIENT_FORMATS = {
    "claude": "json",
    "cursor": "json",
    "codex": "toml",
    "opencode": "jsonc",
}
_NUMBER_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")


@dataclass(frozen=True)
class ClientSpec:
    """One supported MCP client and where its private config lives."""

    key: str
    label: str
    path: Path
    format: str
    client_id: str
    detected: bool


def _env_path(env: Mapping[str, str], name: str) -> Path | None:
    raw = env.get(name, "").strip()
    return Path(raw).expanduser() if raw else None


def _opencode_path(root: Path) -> Path:
    jsonc = root / "opencode.jsonc"
    plain = root / "opencode.json"
    if jsonc.exists():
        return jsonc
    if plain.exists():
        return plain
    return jsonc


def _exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def detect_clients(
    *,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    project: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> list[ClientSpec]:
    """Return every supported client with a detected flag.

    Detection uses the private config location, the project config location
    and the executable. A missing config file is still a valid target when the
    client itself is installed.
    """

    env = os.environ if env is None else env
    home = Path.home() if home is None else Path(home).expanduser()
    project = Path.cwd() if project is None else Path(project).expanduser()

    claude_base = _env_path(env, "CLAUDE_CONFIG_DIR") or home
    claude_path = claude_base / ".claude.json"
    claude_detected = any(
        (
            _exists(claude_path),
            _exists(claude_base / ".claude"),
            _exists(project / ".mcp.json"),
            _exists(project / ".claude"),
            bool(which("claude")),
        )
    )

    cursor_path = home / ".cursor" / "mcp.json"
    cursor_detected = any(
        (
            _exists(cursor_path),
            _exists(home / ".cursor"),
            _exists(project / ".cursor"),
            bool(which("cursor")),
        )
    )

    codex_home = _env_path(env, "CODEX_HOME") or (home / ".codex")
    codex_path = codex_home / "config.toml"
    codex_detected = any(
        (
            _exists(codex_path),
            _exists(codex_home),
            _exists(project / ".codex"),
            bool(which("codex")),
        )
    )

    xdg = _env_path(env, "XDG_CONFIG_HOME")
    opencode_path = _opencode_path(Path(xdg) / "opencode" if xdg else home / ".config" / "opencode")
    opencode_detected = any(
        (
            _exists(opencode_path),
            _exists(opencode_path.parent),
            _exists(project / "opencode.json"),
            _exists(project / "opencode.jsonc"),
            _exists(project / ".opencode"),
            bool(which("opencode")),
        )
    )

    return [
        ClientSpec("claude", CLIENT_LABELS["claude"], claude_path, "json", CLIENT_IDS["claude"], claude_detected),
        ClientSpec("cursor", CLIENT_LABELS["cursor"], cursor_path, "json", CLIENT_IDS["cursor"], cursor_detected),
        ClientSpec("codex", CLIENT_LABELS["codex"], codex_path, "toml", CLIENT_IDS["codex"], codex_detected),
        ClientSpec(
            "opencode",
            CLIENT_LABELS["opencode"],
            opencode_path,
            "jsonc",
            CLIENT_IDS["opencode"],
            opencode_detected,
        ),
    ]


def select_clients(
    specs: Sequence[ClientSpec],
    requested: Iterable[str] | None = None,
) -> list[ClientSpec]:
    """Resolve an explicit client list, or return the detected clients."""

    names = [part.strip().lower() for part in (requested or ()) if part.strip()]
    if not names:
        selected = [spec for spec in specs if spec.detected]
        if not selected:
            raise ValidationError(
                "No supported MCP client was detected.",
                hint=(
                    "Install Claude Code, Cursor, Codex or OpenCode, or pass "
                    "--client claude (or cursor, codex, opencode)."
                ),
            )
        return selected
    if "auto" in names:
        if len(names) > 1:
            raise ValidationError("--client auto cannot be combined with a client name.")
        return select_clients(specs, None)
    unknown = sorted(set(names) - set(CLIENT_KEYS) - {"all"})
    if unknown:
        raise ValidationError(
            f"Unknown client: {', '.join(unknown)}.",
            hint="Use claude, cursor, codex, opencode or all.",
        )
    if "all" in names:
        return list(specs)
    wanted = set(names)
    return [spec for spec in specs if spec.key in wanted]


def normalize_owner(owner: str) -> str:
    return str(owner).strip().lower()


def normalize_model(model: str) -> str:
    return str(model).strip()


def install_state_path(home: Path, owner: str, model: str) -> Path:
    digest = hashlib.sha256(f"{owner}\0{model}".encode("utf-8")).hexdigest()[:24]
    return Path(home) / "install" / f"{digest}.json"


def read_install_state(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def resolve_mcp_command() -> str:
    """Prefer the console script beside the running interpreter."""

    executable = "atwintology-mcp.exe" if os.name == "nt" else "atwintology-mcp"
    candidate = Path(sys.executable).resolve().parent / executable
    if candidate.is_file():
        return str(candidate)
    return shutil.which("atwintology-mcp") or "atwintology-mcp"


def build_server_args(
    *,
    owner: str,
    model: str,
    client_id: str,
    write: bool,
    app_home: Path,
    default_home: Path,
) -> list[str]:
    args = ["--owner", owner, "--scope", "agent" if write else "collated", "--model", model]
    if write:
        args.append("--write")
    if app_home.resolve() != default_home.resolve():
        args += ["--home", str(app_home)]
    args += ["--client-id", client_id, "--detect-workspace"]
    return args


def build_json_entry(
    *,
    command: str,
    args: Sequence[str],
    token: str,
) -> dict[str, Any]:
    return {"command": command, "args": list(args), "env": {TOKEN_ENV: token}}


def build_opencode_entry(
    *,
    command: str,
    args: Sequence[str],
    token: str,
) -> dict[str, Any]:
    return {
        "type": "local",
        "command": [command, *args],
        "environment": {TOKEN_ENV: token},
    }


def _json_config_dump(data: Mapping[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def patch_json_mcp(text: str, entry: Mapping[str, Any]) -> str:
    """Insert or replace one ``mcpServers.atwintology`` entry."""

    try:
        data = json.loads(text) if text.strip() else {}
    except json.JSONDecodeError as error:
        raise ValidationError(f"The MCP config is not valid JSON: {error.msg}.") from error
    if not isinstance(data, dict):
        raise ValidationError("The MCP config must be a JSON object.")
    servers = data.get("mcpServers")
    if servers is None:
        servers = {}
        data["mcpServers"] = servers
    if not isinstance(servers, dict):
        raise ValidationError("The MCP config field mcpServers must be a JSON object.")
    servers[SERVER_NAME] = dict(entry)
    return _json_config_dump(data)


def _toml_string(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _toml_array(values: Sequence[str]) -> str:
    return "[" + ", ".join(_toml_string(value) for value in values) + "]"


def _toml_header_path(line: str) -> tuple[str, ...] | None:
    stripped = line.strip()
    if not stripped.startswith("[") or stripped.startswith("[["):
        return None
    end = stripped.find("]")
    if end < 0:
        return None
    return _split_toml_key(stripped[1:end])


def _split_toml_key(raw: str) -> tuple[str, ...]:
    parts: list[str] = []
    buffer: list[str] = []
    quote = ""
    escaped = False
    for char in raw:
        if quote:
            if escaped:
                buffer.append(char)
                escaped = False
            elif char == "\\" and quote == '"':
                escaped = True
            elif char == quote:
                quote = ""
            else:
                buffer.append(char)
        elif char in "\"'":
            quote = char
        elif char == ".":
            parts.append("".join(buffer).strip())
            buffer = []
        elif not char.isspace():
            buffer.append(char)
    parts.append("".join(buffer).strip())
    return tuple(part for part in parts if part)


def _codex_block(command: str, args: Sequence[str], token: str) -> str:
    return "\n".join(
        (
            f"[mcp_servers.{SERVER_NAME}]",
            f"command = {_toml_string(command)}",
            f"args = {_toml_array(args)}",
            f"env = {{ {_toml_string(TOKEN_ENV)} = {_toml_string(token)} }}",
        )
    )


def _validate_toml(text: str) -> None:
    try:
        import tomllib
    except ModuleNotFoundError:
        try:
            import tomli as tomllib  # type: ignore[no-redef]
        except ModuleNotFoundError:
            return
    try:
        tomllib.loads(text)
    except Exception as error:  # tomllib and tomli expose different parse errors.
        raise ValidationError(f"The Codex config is not valid TOML: {error}.") from error


def patch_codex_toml(text: str, command: str, args: Sequence[str], token: str) -> str:
    """Replace the atwintology Codex table and preserve every other byte."""

    _validate_toml(text)
    block = _codex_block(command, args, token) + "\n"
    lines = text.splitlines(keepends=True)
    headers: list[tuple[int, tuple[str, ...]]] = []
    for index, line in enumerate(lines):
        path = _toml_header_path(line)
        if path is not None:
            headers.append((index, path))
    ranges: list[tuple[int, int]] = []
    for position, (index, path) in enumerate(headers):
        end = headers[position + 1][0] if position + 1 < len(headers) else len(lines)
        if path[:2] == ("mcp_servers", SERVER_NAME):
            ranges.append((index, end))

    if not ranges:
        if not text:
            result = block
        elif text.endswith(("\n", "\r")):
            result = text + "\n" + block
        else:
            result = text + "\n\n" + block
        _validate_toml(result)
        return result

    first_start = ranges[0][0]
    merged: list[str] = []
    for index, line in enumerate(lines):
        if index == first_start:
            merged.append(block)
        if any(start <= index < end for start, end in ranges):
            continue
        merged.append(line)
    result = "".join(merged)
    if not result.endswith(("\n", "\r")):
        result += "\n"
    _validate_toml(result)
    return result


# ---------------------------------------------------------------------------
# JSONC (OpenCode) — a small parser that keeps every comment outside the edited
# server entry. It intentionally understands JSONC, not JSON5.
# ---------------------------------------------------------------------------


@dataclass
class _JsoncToken:
    kind: str
    value: Any
    start: int
    end: int


@dataclass
class _JsoncMember:
    key: str
    key_start: int
    key_end: int
    value: "_JsoncNode"
    comma: _JsoncToken | None


@dataclass
class _JsoncNode:
    kind: str
    start: int
    end: int
    value: Any = None
    members: list[_JsoncMember] = field(default_factory=list)
    items: list["_JsoncNode"] = field(default_factory=list)
    open: _JsoncToken | None = None
    close: _JsoncToken | None = None


class _JsoncParser:
    def __init__(self, tokens: Sequence[_JsoncToken]) -> None:
        self.tokens = tokens
        self.position = 0

    def peek(self) -> _JsoncToken | None:
        if self.position >= len(self.tokens):
            return None
        return self.tokens[self.position]

    def take(self) -> _JsoncToken:
        token = self.peek()
        if token is None:
            raise ValidationError("Unexpected end of JSONC config.")
        self.position += 1
        return token

    def parse(self) -> _JsoncNode:
        if not self.tokens:
            raise ValidationError("The OpenCode config is empty.")
        root = self.value()
        token = self.peek()
        if token is not None:
            raise ValidationError(f"Unexpected JSONC token {token.kind!r} at offset {token.start}.")
        return root

    def value(self) -> _JsoncNode:
        token = self.take()
        if token.kind == "{":
            return self.object(token)
        if token.kind == "[":
            return self.array(token)
        if token.kind in {"string", "number", "literal"}:
            return _JsoncNode("scalar", token.start, token.end, value=token.value)
        raise ValidationError(f"Unexpected JSONC token {token.kind!r} at offset {token.start}.")

    def object(self, opening: _JsoncToken) -> _JsoncNode:
        members: list[_JsoncMember] = []
        while True:
            token = self.peek()
            if token is None:
                raise ValidationError("Unterminated JSONC object.")
            if token.kind == "}":
                closing = self.take()
                return _JsoncNode(
                    "object",
                    opening.start,
                    closing.end,
                    members=members,
                    open=opening,
                    close=closing,
                )
            if token.kind != "string":
                raise ValidationError(f"Expected an object key at offset {token.start}.")
            key = token.value
            self.take()
            colon = self.take()
            if colon.kind != ":":
                raise ValidationError(f"Expected ':' after key {key!r}.")
            value = self.value()
            comma: _JsoncToken | None = None
            following = self.peek()
            if following is not None and following.kind == ",":
                comma = self.take()
            elif following is None or following.kind != "}":
                raise ValidationError(f"Expected ',' or '}}' after key {key!r}.")
            members.append(_JsoncMember(key, token.start, token.end, value, comma))

    def array(self, opening: _JsoncToken) -> _JsoncNode:
        items: list[_JsoncNode] = []
        while True:
            token = self.peek()
            if token is None:
                raise ValidationError("Unterminated JSONC array.")
            if token.kind == "]":
                closing = self.take()
                return _JsoncNode(
                    "array",
                    opening.start,
                    closing.end,
                    items=items,
                    open=opening,
                    close=closing,
                )
            items.append(self.value())
            following = self.peek()
            if following is not None and following.kind == ",":
                self.take()
            elif following is None or following.kind != "]":
                raise ValidationError("Expected ',' or ']' after an array item.")


def _jsonc_tokens(text: str) -> list[_JsoncToken]:
    tokens: list[_JsoncToken] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n":
            index += 1
            continue
        if char == "/" and index + 1 < length:
            next_char = text[index + 1]
            if next_char == "/":
                index += 2
                while index < length and text[index] not in "\r\n":
                    index += 1
                continue
            if next_char == "*":
                end = text.find("*/", index + 2)
                if end < 0:
                    raise ValidationError("Unterminated JSONC block comment.")
                index = end + 2
                continue
        if char in "{}[]:,":
            tokens.append(_JsoncToken(char, char, index, index + 1))
            index += 1
            continue
        if char == '"':
            cursor = index + 1
            escaped = False
            while cursor < length:
                current = text[cursor]
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    cursor += 1
                    break
                cursor += 1
            else:
                raise ValidationError("Unterminated JSONC string.")
            raw = text[index:cursor]
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as error:
                raise ValidationError(f"Invalid JSONC string at offset {index}.") from error
            tokens.append(_JsoncToken("string", value, index, cursor))
            index = cursor
            continue
        match = _NUMBER_RE.match(text, index)
        if match:
            raw = match.group(0)
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as error:
                raise ValidationError(f"Invalid JSONC number at offset {index}.") from error
            tokens.append(_JsoncToken("number", value, index, match.end()))
            index = match.end()
            continue
        for literal, value in (("true", True), ("false", False), ("null", None)):
            if text.startswith(literal, index):
                tokens.append(_JsoncToken("literal", value, index, index + len(literal)))
                index += len(literal)
                break
        else:
            raise ValidationError(f"Unexpected character in JSONC config at offset {index}.")
    return tokens


def _parse_jsonc(text: str) -> _JsoncNode:
    return _JsoncParser(_jsonc_tokens(text)).parse()


def _find_member(node: _JsoncNode, key: str) -> _JsoncMember | None:
    for member in node.members:
        if member.key == key:
            return member
    return None


def _line_start(text: str, position: int) -> int:
    return text.rfind("\n", 0, position) + 1


def _indent_at(text: str, position: int) -> str:
    prefix = text[_line_start(text, position) : position]
    return prefix if not prefix.strip() else ""


def _line_has_only_indent(text: str, position: int) -> bool:
    return not text[_line_start(text, position) : position].strip()


def _is_multiline(text: str, node: _JsoncNode) -> bool:
    if "\n" not in text[node.start : node.end]:
        return False
    if node.close is None:
        return False
    return _line_has_only_indent(text, node.close.start)


def _format_value(value: Any, indent: str, multiline: bool) -> str:
    if multiline:
        raw = json.dumps(value, ensure_ascii=False, indent=2)
        lines = raw.splitlines()
        if len(lines) > 1:
            lines = [lines[0], *(indent + line for line in lines[1:])]
        return "\n".join(lines)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _format_member(key: str, value: Any, indent: str, multiline: bool) -> str:
    key_json = json.dumps(key, ensure_ascii=False)
    return f"{indent}{key_json}: {_format_value(value, indent, multiline)}"


def _apply_edits(text: str, edits: Sequence[tuple[int, int, str]]) -> str:
    result = text
    for start, end, replacement in sorted(edits, key=lambda edit: (edit[0], edit[1]), reverse=True):
        result = result[:start] + replacement + result[end:]
    return result


def _insert_member(text: str, node: _JsoncNode, key: str, value: Any) -> str:
    if node.kind != "object" or node.close is None:
        raise ValidationError("The OpenCode config path is not an object.")
    if _find_member(node, key) is not None:
        raise ValidationError(f"The OpenCode config already contains {key!r}.")
    if not node.members:
        # An empty object can either be expanded or stay on one line.
        if _is_multiline(text, node):
            indent = _indent_at(text, node.close.start) + "  "
            member = _format_member(key, value, indent, True)
            start = _line_start(text, node.close.start)
            return _apply_edits(text, [(start, start, member + "\n")])
        compact = _format_member(key, value, "", False)
        return _apply_edits(text, [(node.close.start, node.close.start, compact)])

    multiline = _is_multiline(text, node)
    last = node.members[-1]
    edits: list[tuple[int, int, str]] = []
    if last.comma is None:
        edits.append((last.value.end, last.value.end, ","))

    if not multiline:
        member = _format_member(key, value, "", False)
        edits.append((node.close.start, node.close.start, member))
        return _apply_edits(text, edits)

    close_indent = _indent_at(text, node.close.start)
    member_indent = _indent_at(text, node.members[0].key_start) or close_indent + "  "
    if member_indent == close_indent:
        member_indent += "  "
    member = _format_member(key, value, member_indent, True)
    insert_at = _line_start(text, node.close.start)
    edits.append((insert_at, insert_at, member + "\n"))
    return _apply_edits(text, edits)


def _replace_member(text: str, node: _JsoncNode, member: _JsoncMember, value: Any) -> str:
    if node.close is None:
        raise ValidationError("The OpenCode config path is not an object.")
    multiline = _is_multiline(text, node)
    indent = _indent_at(text, member.key_start)
    formatted = _format_value(value, indent, multiline)
    return _apply_edits(text, [(member.value.start, member.value.end, formatted)])


def patch_opencode_jsonc(text: str, entry: Mapping[str, Any]) -> str:
    """Set ``mcp.servers.atwintology`` in an OpenCode JSON/JSONC config."""

    root = _parse_jsonc(text)
    if root.kind != "object":
        raise ValidationError("The OpenCode config must be an object.")
    mcp = _find_member(root, "mcp")
    if mcp is None:
        value = {"servers": {SERVER_NAME: dict(entry)}}
        result = _insert_member(text, root, "mcp", value)
        _parse_jsonc(result)
        return result
    if mcp.value.kind != "object":
        raise ValidationError("The OpenCode config field mcp must be an object.")
    servers = _find_member(mcp.value, "servers")
    if servers is None:
        result = _insert_member(text, mcp.value, "servers", {SERVER_NAME: dict(entry)})
        _parse_jsonc(result)
        return result
    if servers.value.kind != "object":
        raise ValidationError("The OpenCode config field mcp.servers must be an object.")
    target = _find_member(servers.value, SERVER_NAME)
    if target is None:
        result = _insert_member(text, servers.value, SERVER_NAME, dict(entry))
    else:
        result = _replace_member(text, servers.value, target, dict(entry))
    _parse_jsonc(result)
    return result


def new_opencode_config(entry: Mapping[str, Any]) -> str:
    return _json_config_dump(
        {
            "$schema": "https://opencode.ai/config.json",
            "mcp": {"servers": {SERVER_NAME: dict(entry)}},
        }
    )


# ---------------------------------------------------------------------------
# File operations
# ---------------------------------------------------------------------------


RULE_BEGIN = "<!-- atwintology:begin -->"
RULE_END = "<!-- atwintology:end -->"
CURSOR_FRONTMATTER = (
    "---\n"
    "description: Shared ATWINtology language for this project\n"
    "alwaysApply: true\n"
    "---\n\n"
)


def rule_path(client_key: str, root: Path) -> Path:
    """Where the always-loaded language rule belongs for one client."""

    base = Path(root).expanduser()
    if client_key == "claude":
        return base / "CLAUDE.md"
    if client_key == "cursor":
        return base / ".cursor" / "rules" / "atwintology.mdc"
    if client_key in {"codex", "opencode"}:
        return base / "AGENTS.md"
    raise ValidationError(f"Unknown client: {client_key}.")


def merge_marked_rule(existing: str | None, rule: str, label: str = "") -> str:
    """Insert or replace the marked rule without touching other instructions.

    A file with unbalanced, reversed or duplicated ATWINtology markers is
    refused rather than appended to: an always-loaded rule that silently keeps a
    stale half has no safe merge.
    """

    block = f"{RULE_BEGIN}\n{rule.strip()}\n{RULE_END}"
    if existing is None or not existing.strip():
        return block + "\n"
    begins = existing.count(RULE_BEGIN)
    ends = existing.count(RULE_END)
    if begins == 0 and ends == 0:
        separator = (
            "" if existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
        )
        return existing + separator + block + "\n"
    where = f" in {label}" if label else ""
    if begins != 1 or ends != 1:
        raise ValidationError(
            f"the ATWINtology rule markers{where} are unbalanced or duplicated "
            f"({begins} begin, {ends} end); remove the old block before reinstalling"
        )
    begin = existing.find(RULE_BEGIN)
    end = existing.find(RULE_END)
    if end < begin:
        raise ValidationError(
            f"the ATWINtology rule markers{where} are reversed; remove the old block before reinstalling"
        )
    return existing[:begin] + block + existing[end + len(RULE_END) :]


def cursor_rule(rule: str) -> str:
    """The dedicated Cursor rule needs its frontmatter at the top."""

    return CURSOR_FRONTMATTER + rule.strip() + "\n"


def atomic_write_text(path: Path, text: str, *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, mode)
        except OSError:
            pass
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def backup_configs(files: Sequence[tuple[str, Path]], root: Path) -> Path | None:
    """Copy configs that are changing into one private, timestamped folder."""

    existing = [(name, path) for name, path in files if path.exists()]
    if not existing:
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    directory = Path(root) / "install-backups" / stamp
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    for name, path in existing:
        destination = directory / name
        data = path.read_bytes()
        descriptor, temporary = tempfile.mkstemp(prefix=".backup.", dir=str(directory))
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            os.replace(temporary, destination)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    return directory
