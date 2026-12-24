from __future__ import annotations

import importlib.metadata
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from atwintology.app import Runtime
from atwintology.config import load_config
from atwintology.lexicon import LexiconService
from atwintology.retrieval import RetrievalService
from atwintology.semantics_gate import load_semantics
from atwintology.taxonomy import TaxonomyService
from atwintology.translate import TranslationService


class FakeEmbedder:
    """A tiny, deterministic semantic space with inspectable axes."""

    AXES = {
        "thorough": 0,
        "rigorous": 0,
        "verifiable": 0,
        "repeatable": 0,
        "strict": 0,
        "review": 0,
        "spawn": 1,
        "twenty": 1,
        "agents": 1,
        "backlog": 1,
        "robot": 1,
        "walking": 2,
        "roaming": 2,
        "wandering": 2,
        "meandering": 2,
        "route": 2,
        "weather": 3,
        "trace": 4,
        "scaffold": 4,
    }

    def __init__(self, dim: int = 6) -> None:
        self.dim = dim

    @property
    def spec(self):
        from atwintology.providers import EmbeddingSpec

        return EmbeddingSpec("fake", f"fake-{self.dim}", self.dim)

    def embed(self, texts):
        result = []
        for text in texts:
            vector = np.zeros(self.dim, dtype=np.float32)
            import re

            for word in re.findall(r"[a-z]+", text.lower()):
                if word in self.AXES:
                    vector[self.AXES[word]] += 1.0
            if not vector.any():
                digest = __import__("hashlib").sha256(text.encode("utf-8")).digest()
                for index in range(min(self.dim, len(digest))):
                    vector[index] = (digest[index] / 255.0) - 0.5
            norm = float(np.linalg.norm(vector))
            result.append((vector / norm).tolist() if norm else vector.tolist())
        return result


class FakeChat:
    provider = "fake"
    model = "fake-definition-model"

    def __init__(self, payload=None):
        self.payload = payload or {"terms": []}
        self.calls = 0

    def generate(self, system: str, user: str, *, max_tokens: int = 512) -> str:
        self.calls += 1
        payload = self.payload(user) if callable(self.payload) else self.payload
        return json.dumps(payload)


def make_env(
    home: Path,
    *,
    embed_provider: str,
    token: str = "",
    max_body: int = 2_000_000,
    semantics: str = "auto",
    governance: str = "current",
    extra_env: dict[str, str] | None = None,
):
    env = {
        "ATWINTOLOGY_HOME": str(home),
        "ATWINTOLOGY_EMBED_PROVIDER": embed_provider,
        "ATWINTOLOGY_HASH_DIM": "64",
        "ATWINTOLOGY_LLM_PROVIDER": "none",
        "ATWINTOLOGY_MAX_BODY": str(max_body),
        "ATWINTOLOGY_SEMANTICS": semantics,
        "ATWINTOLOGY_GOVERNANCE": governance,
    }
    if extra_env:
        env.update(extra_env)
    if token:
        env["ATWINTOLOGY_TOKEN"] = token
    return env


def make_runtime(
    home: Path,
    *,
    embedder=None,
    chat=None,
    token: str = "",
    max_body: int = 2_000_000,
    semantics: str = "auto",
    governance: str = "current",
    extra_env: dict[str, str] | None = None,
    clock=None,
) -> Runtime:
    provider = "auto" if embedder is not None else "hash"
    config = load_config(
        home=home,
        env=make_env(
            home,
            embed_provider=provider,
            token=token,
            max_body=max_body,
            semantics=semantics,
            governance=governance,
            extra_env=extra_env,
        ),
    )
    if token:
        config = replace(config, token=token)
    service = LexiconService(config, embedder=embedder, chat=chat, clock=clock)
    retrieval = RetrievalService(service)
    translation = TranslationService(service, retrieval)
    taxonomy = TaxonomyService(service, retrieval)
    semantics = load_semantics(config, service.db)
    return Runtime(config, service, retrieval, translation, semantics, taxonomy)


def mcp_tool_golden_path() -> Path:
    """Select the pinned tool contract for the installed MCP SDK line.

    The two SDK lines differ in generated JSON Schema detail (for example 2.3
    emits more Pydantic property ``title`` keys), not in tool names, bounds,
    annotations or semantics. Each supported SDK line still gets an exact
    golden rather than a relaxed comparison.
    """
    version = importlib.metadata.version("mcp")
    major, minor, *_ = version.split(".")
    return Path(__file__).parent / "golden" / f"mcp_tools-{major}.{minor}.json"


@pytest.fixture
def runtime(tmp_path):
    result = make_runtime(tmp_path)
    yield result
    result.close()


@pytest.fixture
def fake_runtime(tmp_path):
    result = make_runtime(
        tmp_path,
        embedder=FakeEmbedder(),
        chat=FakeChat(),
    )
    yield result
    result.close()
