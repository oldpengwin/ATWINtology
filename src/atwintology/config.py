"""Environment-backed configuration with bounded values."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit, urlunsplit

from .errors import ConfigError

DEFAULT_PORT = 8755
DEFAULT_HOME = ".atwintology"
DEFAULT_IRI_BASE = "https://atwintology.example/id/"


def _text(env: Mapping[str, str], name: str, default: str = "") -> str:
    return str(env.get(name, default) or "").strip()


def _bounded_int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = _text(env, name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}")
    return value


def _bounded_float(
    env: Mapping[str, str], name: str, default: float, low: float, high: float
) -> float:
    raw = _text(env, name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number") from exc
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}")
    return value


def _choice(env: Mapping[str, str], name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = _text(env, name, default).lower()
    if value not in allowed:
        raise ConfigError(f"{name} must be one of: {', '.join(allowed)}")
    return value


def _display_url(url: str) -> str:
    """Return a diagnostic-safe URL without credentials, query, or fragment."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "<invalid>"
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if port is not None:
        host = f"{host}:{port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def _origins(env: Mapping[str, str]) -> tuple[str, ...]:
    raw = _text(env, "ATWINTOLOGY_ALLOWED_ORIGINS")
    if not raw:
        return ()
    return tuple(item.strip().rstrip("/") for item in raw.split(",") if item.strip())


def _iri_base(env: Mapping[str, str], name: str, default: str) -> str:
    raw = _text(env, name, default) or default
    try:
        parts = urlsplit(raw)
        valid = (
            parts.scheme in {"http", "https"}
            and bool(parts.netloc)
            and not parts.query
            and not parts.fragment
        )
        parts.port
    except ValueError:
        valid = False
    if not valid:
        raise ConfigError(
            f"{name} must be an absolute http(s) IRI prefix without query or fragment"
        )
    return raw if raw.endswith("/") else raw + "/"


@dataclass(frozen=True)
class Config:
    home: Path
    db_path: Path
    iri_base: str = DEFAULT_IRI_BASE
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    token: str = ""
    llm_provider: str = "auto"
    chat_model: str = ""
    embed_provider: str = "auto"
    embed_model: str = ""
    hash_dim: int = 384
    ollama_url: str = "http://127.0.0.1:11434"
    openai_url: str = "http://127.0.0.1:1234/v1"
    openai_key: str = ""
    llm_timeout: float = 30.0
    embed_timeout: float = 20.0
    max_body_bytes: int = 2_000_000
    max_text_chars: int = 20_000
    allowed_origins: tuple[str, ...] = ()
    sense_merge: float = 0.78
    sense_assign_min: float = 0.22
    sense_margin_min: float = 0.03
    retrieval_min: float = 0.22
    translation_min: float = 0.70
    clarify_min: float = 0.93
    grid_label_limit: int = 80
    agent_sync_required: bool = True
    agent_max_lag: int = 64
    semantics: str = "auto"
    governance: str = "current"

    def ensure_home(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def public(self) -> dict:
        """Configuration safe to display. Never includes the access token."""
        return {
            "home": str(self.home),
            "database": str(self.db_path),
            "iri_base": self.iri_base,
            "host": self.host,
            "port": self.port,
            "auth_required": bool(self.token),
            "llm_provider": self.llm_provider,
            "chat_model": self.chat_model or "auto",
            "embed_provider": self.embed_provider,
            "embed_model": self.embed_model or "auto",
            "hash_dim": self.hash_dim,
            "ollama_url": _display_url(self.ollama_url),
            "openai_url": _display_url(self.openai_url),
            "max_body_bytes": self.max_body_bytes,
            "max_text_chars": self.max_text_chars,
            "sense_merge": self.sense_merge,
            "sense_assign_min": self.sense_assign_min,
            "sense_margin_min": self.sense_margin_min,
            "retrieval_min": self.retrieval_min,
            "translation_min": self.translation_min,
            "clarify_min": self.clarify_min,
            "agent_sync_required": self.agent_sync_required,
            "agent_max_lag": self.agent_max_lag,
            "semantics": self.semantics,
            "governance": self.governance,
        }


def load_config(home: str | Path | None = None, env: Mapping[str, str] | None = None) -> Config:
    source = os.environ if env is None else env
    requested = home if home is not None else _text(source, "ATWINTOLOGY_HOME")
    root = Path(requested or (Path.home() / DEFAULT_HOME)).expanduser()
    db_raw = _text(source, "ATWINTOLOGY_DB")
    db_path = Path(db_raw).expanduser() if db_raw else root / "lexicon.db"
    host = _text(source, "ATWINTOLOGY_HOST", "127.0.0.1") or "127.0.0.1"
    token = _text(source, "ATWINTOLOGY_TOKEN")
    if not is_loopback_host(host) and not token:
        raise ConfigError(
            "A non-loopback bind requires ATWINTOLOGY_TOKEN",
            hint="Set a long random token or bind 127.0.0.1.",
        )
    return Config(
        home=root,
        db_path=db_path,
        iri_base=_iri_base(source, "ATWINTOLOGY_IRI_BASE", DEFAULT_IRI_BASE),
        host=host,
        port=_bounded_int(source, "ATWINTOLOGY_PORT", DEFAULT_PORT, 1, 65535),
        token=token,
        llm_provider=_choice(
            source, "ATWINTOLOGY_LLM_PROVIDER", "auto", ("auto", "ollama", "openai", "none")
        ),
        chat_model=_text(source, "ATWINTOLOGY_CHAT_MODEL"),
        embed_provider=_choice(
            source,
            "ATWINTOLOGY_EMBED_PROVIDER",
            "auto",
            ("auto", "ollama", "openai", "hash"),
        ),
        embed_model=_text(source, "ATWINTOLOGY_EMBED_MODEL"),
        hash_dim=_bounded_int(source, "ATWINTOLOGY_HASH_DIM", 384, 64, 4096),
        ollama_url=_text(source, "ATWINTOLOGY_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
        openai_url=_text(source, "ATWINTOLOGY_OPENAI_URL", "http://127.0.0.1:1234/v1").rstrip("/"),
        openai_key=_text(source, "ATWINTOLOGY_OPENAI_KEY"),
        llm_timeout=_bounded_float(source, "ATWINTOLOGY_LLM_TIMEOUT", 30.0, 1.0, 300.0),
        embed_timeout=_bounded_float(source, "ATWINTOLOGY_EMBED_TIMEOUT", 20.0, 1.0, 120.0),
        max_body_bytes=_bounded_int(source, "ATWINTOLOGY_MAX_BODY", 2_000_000, 16_384, 16_000_000),
        max_text_chars=_bounded_int(source, "ATWINTOLOGY_MAX_TEXT", 20_000, 256, 200_000),
        allowed_origins=_origins(source),
        sense_merge=_bounded_float(source, "ATWINTOLOGY_SENSE_MERGE", 0.78, 0.0, 1.0),
        sense_assign_min=_bounded_float(
            source, "ATWINTOLOGY_SENSE_ASSIGN_MIN", 0.22, 0.0, 1.0
        ),
        sense_margin_min=_bounded_float(
            source, "ATWINTOLOGY_SENSE_MARGIN_MIN", 0.03, 0.0, 1.0
        ),
        retrieval_min=_bounded_float(source, "ATWINTOLOGY_RETRIEVAL_MIN", 0.22, 0.0, 1.0),
        translation_min=_bounded_float(
            source, "ATWINTOLOGY_TRANSLATION_MIN", 0.70, 0.0, 1.0
        ),
        clarify_min=_bounded_float(source, "ATWINTOLOGY_CLARIFY_MIN", 0.93, 0.0, 1.0),
        grid_label_limit=_bounded_int(source, "ATWINTOLOGY_GRID_LABELS", 80, 8, 500),
        agent_sync_required=_choice(
            source, "ATWINTOLOGY_AGENT_SYNC", "strict", ("strict", "off")
        )
        == "strict",
        agent_max_lag=_bounded_int(
            source, "ATWINTOLOGY_AGENT_MAX_LAG", 64, 0, 100_000
        ),
        semantics=_choice(
            source, "ATWINTOLOGY_SEMANTICS", "auto", ("auto", "on", "off")
        ),
        governance=_choice(
            source, "ATWINTOLOGY_GOVERNANCE", "current", ("current", "steward")
        ),
    )


def is_loopback_host(host: str) -> bool:
    return host in {"127.0.0.1", "::1", "localhost"}
