"""Load the optional semantic layer without importing its dependencies.

The core lexicon is useful without RDFLib, OWL-RL or pyshacl. This gate probes
the optional imports only when the caller asks for the semantic layer and gives
the API, CLI, MCP and UI one explicit "not installed" state to report.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from .config import Config
from .db import Database
from .errors import ConfigError, SemanticUnavailable

SEMANTIC_MODULES = ("rdflib", "pyshacl", "owlrl")
SEMANTIC_INSTALL = "pip install 'atwintology[semantics]'"


class DisabledSemantics:
    """The stable shape of an explicitly unavailable or uninstalled layer."""

    available = False

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def status(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "reason": self.reason,
            "install": SEMANTIC_INSTALL,
        }

    def _unavailable(self, *args: Any, **kwargs: Any) -> Any:
        raise SemanticUnavailable(
            "The semantic layer is not available",
            hint=f"{self.reason}. Install it with {SEMANTIC_INSTALL}.",
        )

    describe = _unavailable
    validate = _unavailable
    export = _unavailable
    mappings = _unavailable
    query = _unavailable
    graph = _unavailable


def load_semantics(config: Config, db: Database) -> Any:
    """Return a live semantic service or a disabled stand-in."""
    if config.semantics == "off":
        return DisabledSemantics("ATWINTOLOGY_SEMANTICS=off")
    missing = [
        name for name in SEMANTIC_MODULES if importlib.util.find_spec(name) is None
    ]
    if missing:
        if config.semantics == "on":
            raise ConfigError(
                "ATWINTOLOGY_SEMANTICS=on requires the semantic extra",
                hint=f"Install it with {SEMANTIC_INSTALL}.",
            )
        return DisabledSemantics(
            "the semantic extra is not installed (missing " + ", ".join(missing) + ")"
        )
    from .semantics import SemanticService

    return SemanticService(config, db)
