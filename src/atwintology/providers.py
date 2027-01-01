"""Local model gateways: embeddings, optional definition generation, and health.

The embedding space is part of the database identity. A store created with one
model never silently mixes vectors from another. A different model is an
explicit reindex operation.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol, Sequence

import numpy as np

from . import __version__
from .config import Config
from .db import Database
from .errors import ConfigError, ModelOutputError, ProviderUnavailable
from .tokenize import LETTER_RE, STOPWORDS, normalize_surface, tokenize

LOG = logging.getLogger(__name__)
MAX_RESPONSE_BYTES = 8_000_000
MODEL_REQUEST_RETRIES = 1


class _CacheMissInTransaction(RuntimeError):
    """A batched write must roll back if it would compute an embedding."""


@dataclass(frozen=True)
class EmbeddingSpec:
    provider: str
    model: str
    dim: int
    builtin: bool = False


class Embedder(Protocol):
    @property
    def spec(self) -> EmbeddingSpec: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class ChatProvider(Protocol):
    provider: str
    model: str

    def generate(self, system: str, user: str, *, max_tokens: int = 512) -> str: ...


class _EndpointFailure(Exception):
    def __init__(self, retryable: bool) -> None:
        super().__init__("endpoint failure")
        self.retryable = retryable


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """A model gateway must not move the request (and its Authorization) to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _RefuseRedirects)


def _validate_provider_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ConfigError(
            f"Unsupported model endpoint URL scheme: {parsed.scheme or 'missing'}",
            hint="Use an http:// or https:// URL for model endpoints.",
        )
    return url


def _read_json(
    url: str,
    *,
    method: str = "GET",
    payload: bool = False,
    body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> Any:
    _validate_provider_url(url)
    data = None
    request_headers = {"Accept": "application/json", "User-Agent": f"ATWINtology/{__version__}"}
    if headers:
        request_headers.update(headers)
    if payload:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        retryable = exc.code == 429 or exc.code >= 500
        LOG.warning("model endpoint returned HTTP %s", exc.code)
        raise _EndpointFailure(retryable=retryable) from exc
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        LOG.warning("model endpoint was unreachable: %s", type(exc).__name__)
        raise _EndpointFailure(retryable=True) from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProviderUnavailable("The model endpoint returned an oversized response")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ProviderUnavailable("The model endpoint returned invalid JSON") from exc


def _request_json(
    url: str,
    *,
    method: str = "GET",
    payload: bool = False,
    body: Any = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> Any:
    for attempt in range(MODEL_REQUEST_RETRIES + 1):
        try:
            return _read_json(
                url,
                method=method,
                payload=payload,
                body=body,
                headers=headers,
                timeout=timeout,
            )
        except _EndpointFailure as exc:
            if not exc.retryable or attempt >= MODEL_REQUEST_RETRIES:
                raise ProviderUnavailable(
                    "The configured model endpoint did not answer successfully",
                    hint="Start the local model service or change the provider.",
                ) from exc
            time.sleep(0.15)
    raise ProviderUnavailable("The configured model endpoint did not answer successfully")


def _validated_vectors(items: Sequence[Any], expected: int | None = None) -> list[list[float]]:
    vectors: list[list[float]] = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("value", item.get("embedding"))
        if not isinstance(item, (list, tuple)) or not item:
            raise ProviderUnavailable("The embedding endpoint returned an unexpected shape")
        try:
            vector = [float(value) for value in item]
        except (TypeError, ValueError) as exc:
            raise ProviderUnavailable("The embedding endpoint returned a non-numeric vector") from exc
        if not all(math.isfinite(value) for value in vector):
            raise ProviderUnavailable("The embedding endpoint returned a non-finite vector")
        if expected is not None and len(vector) != expected:
            raise ProviderUnavailable("The embedding endpoint returned inconsistent dimensions")
        vectors.append(vector)
    if expected is not None and len(vectors) != expected:
        raise ProviderUnavailable("The embedding endpoint returned the wrong number of vectors")
    return vectors


def _normalize(vector: Sequence[float]) -> list[float]:
    try:
        array = np.asarray(vector, dtype=np.float32)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ProviderUnavailable("The embedding endpoint returned a non-numeric vector") from exc
    if not np.all(np.isfinite(array)):
        raise ProviderUnavailable("The embedding endpoint returned a non-finite vector")
    norm = float(np.linalg.norm(array))
    if not math.isfinite(norm):
        raise ProviderUnavailable("The embedding endpoint returned a non-finite vector")
    if norm == 0.0:
        raise ProviderUnavailable("The embedding endpoint returned a zero vector")
    return (array / norm).astype(np.float32).tolist()


def _ollama_tags(base_url: str, timeout: float = 4.0) -> list[dict[str, Any]]:
    payload = _request_json(f"{base_url.rstrip('/')}/api/tags", timeout=timeout)
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        raise ProviderUnavailable("The Ollama endpoint did not return a model list")
    return [item for item in models if isinstance(item, dict)]


def _is_embedding_model(item: dict[str, Any]) -> bool:
    name = str(item.get("name", "")).lower()
    raw_caps = item.get("capabilities")
    caps = {str(cap).lower() for cap in raw_caps} if isinstance(raw_caps, list) else set()
    if "embedding" in caps:
        return True
    return "embed" in name or "nomic" in name or "bge-" in name or "mxbai" in name


def _is_chat_model(item: dict[str, Any]) -> bool:
    name = str(item.get("name", "")).lower()
    raw_caps = item.get("capabilities")
    caps = {str(cap).lower() for cap in raw_caps} if isinstance(raw_caps, list) else set()
    if not caps:
        return not any(hint in name for hint in ("embed", "nomic", "bge-", "mxbai"))
    return bool(caps & {"completion", "tools", "insert"}) and not _is_embedding_model(item)


def _model_size(item: dict[str, Any]) -> int:
    size = item.get("size")
    return size if isinstance(size, int) and not isinstance(size, bool) else 0


def _pick_ollama_model(base_url: str, kind: str, timeout: float = 4.0) -> tuple[str, list[dict[str, Any]]]:
    models = _ollama_tags(base_url, timeout=timeout)
    candidates = [item for item in models if (_is_embedding_model if kind == "embedding" else _is_chat_model)(item)]
    if not candidates:
        raise ProviderUnavailable(f"No {kind} model was found at the local Ollama endpoint")
    candidates.sort(key=lambda item: (_model_size(item), str(item.get("name", ""))))
    return str(candidates[0].get("name")), models


@lru_cache(maxsize=131072)
def _hash_slot(feature: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    index = int.from_bytes(digest[:4], "little") % dim
    sign = 1.0 if digest[4] & 1 else -1.0
    return index, sign


def _is_content_norm(norm: str) -> bool:
    return (
        norm not in STOPWORDS
        and 2 <= len(norm) <= 64
        and LETTER_RE.search(norm) is not None
        and not norm.isdigit()
    )


@dataclass
class HashEmbedder:
    dim: int = 384

    @property
    def spec(self) -> EmbeddingSpec:
        return EmbeddingSpec("hash", f"hash-{self.dim}", self.dim, builtin=True)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._one(text) for text in texts]

    def _one(self, text: str) -> list[float]:
        vector = np.zeros(self.dim, dtype=np.float32)
        raw_tokens = tokenize(text)
        if not raw_tokens:
            self._add(vector, f"raw:{text.strip() or 'empty'}", 1.0)
            norm = float(np.linalg.norm(vector))
            if norm:
                vector /= norm
            return vector.tolist()
        content = {
            token.start for token in raw_tokens if _is_content_norm(token.norm)
        }
        for token in raw_tokens:
            weight = 1.0 if token.start in content else 0.35
            self._add(vector, f"w:{token.norm}", weight)
            padded = f"<{token.norm}>"
            for width in (3, 4, 5):
                if len(padded) >= width:
                    for index in range(len(padded) - width + 1):
                        self._add(vector, f"c{width}:{padded[index:index + width]}", 0.18)
        normalized = normalize_surface(text).casefold()
        self._add(vector, f"t:{normalized}", 0.15)
        norm = float(np.linalg.norm(vector))
        if norm:
            vector /= norm
        return vector.tolist()

    def _add(self, vector: np.ndarray, feature: str, weight: float) -> None:
        index, sign = _hash_slot(feature, self.dim)
        vector[index] += sign * weight


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, timeout: float, *, dim: int = 0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self._dim = dim

    @property
    def spec(self) -> EmbeddingSpec:
        return EmbeddingSpec("ollama", self.model, self._dim)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = _request_json(
            f"{self.base_url}/api/embed",
            method="POST",
            payload=True,
            body={"model": self.model, "input": list(texts)},
            timeout=self.timeout,
        )
        raw = payload.get("embeddings") if isinstance(payload, dict) else None
        if raw is None and isinstance(payload, dict) and "embedding" in payload:
            raw = [payload["embedding"]]
        if not isinstance(raw, list):
            raise ProviderUnavailable("The embedding endpoint returned an unexpected shape")
        vectors = _validated_vectors(raw)
        if len(vectors) != len(texts):
            raise ProviderUnavailable("The embedding endpoint returned the wrong number of vectors")
        dims = {len(item) for item in vectors}
        if len(dims) != 1:
            raise ProviderUnavailable("The embedding endpoint returned inconsistent dimensions")
        dim = next(iter(dims))
        if self._dim and dim != self._dim:
            raise ProviderUnavailable("The embedding endpoint changed dimensionality")
        self._dim = dim
        return [_normalize(vector) for vector in vectors]

    def health(self) -> dict[str, Any]:
        try:
            models = _ollama_tags(self.base_url, timeout=min(self.timeout, 3.0))
            names = {str(item.get("name")) for item in models}
            return {"ok": self.model in names, "reachable": True, "model_present": self.model in names}
        except ProviderUnavailable:
            return {"ok": False, "reachable": False, "model_present": False}


class OpenAIEmbedder:
    def __init__(
        self, base_url: str, model: str, api_key: str, timeout: float, *, dim: int = 0
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self._dim = dim

    @property
    def spec(self) -> EmbeddingSpec:
        return EmbeddingSpec("openai", self.model, self._dim)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        payload = _request_json(
            f"{self.base_url}/embeddings",
            method="POST",
            payload=True,
            body={"model": self.model, "input": list(texts)},
            headers=headers,
            timeout=self.timeout,
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise ProviderUnavailable("The embedding endpoint returned an unexpected shape")
        raw = [item.get("embedding") if isinstance(item, dict) else item for item in data]
        vectors = _validated_vectors(raw)
        if len(vectors) != len(texts):
            raise ProviderUnavailable("The embedding endpoint returned the wrong number of vectors")
        dims = {len(item) for item in vectors}
        if len(dims) != 1:
            raise ProviderUnavailable("The embedding endpoint returned inconsistent dimensions")
        dim = next(iter(dims))
        if self._dim and dim != self._dim:
            raise ProviderUnavailable("The embedding endpoint changed dimensionality")
        self._dim = dim
        return [_normalize(vector) for vector in vectors]

    def health(self) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            payload = _request_json(
                f"{self.base_url}/models",
                headers=headers,
                timeout=min(self.timeout, 3.0),
            )
            items = payload.get("data") if isinstance(payload, dict) else None
            names = {
                str(item.get("id"))
                for item in (items or [])
                if isinstance(item, dict)
            }
            return {"ok": self.model in names, "reachable": True, "model_present": self.model in names}
        except ProviderUnavailable:
            return {"ok": False, "reachable": False, "model_present": False}


class OllamaChat:
    provider = "ollama"

    def __init__(self, base_url: str, model: str, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def generate(self, system: str, user: str, *, max_tokens: int = 512) -> str:
        payload = _request_json(
            f"{self.base_url}/api/chat",
            method="POST",
            payload=True,
            body={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "stream": False,
                "format": "json",
                "think": False,
                "options": {"temperature": 0.1, "num_predict": max_tokens},
            },
            timeout=self.timeout,
        )
        message = payload.get("message") if isinstance(payload, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise ProviderUnavailable("The chat endpoint returned an unexpected shape")
        return content

    def health(self) -> dict[str, Any]:
        try:
            models = _ollama_tags(self.base_url, timeout=min(self.timeout, 3.0))
            names = {str(item.get("name")) for item in models}
            return {"ok": self.model in names, "reachable": True, "model_present": self.model in names}
        except ProviderUnavailable:
            return {"ok": False, "reachable": False, "model_present": False}


class OpenAIChat:
    provider = "openai"

    def __init__(self, base_url: str, model: str, api_key: str, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def generate(self, system: str, user: str, *, max_tokens: int = 512) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        payload = _request_json(
            f"{self.base_url}/chat/completions",
            method="POST",
            payload=True,
            body={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.1,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
            },
            headers=headers,
            timeout=self.timeout,
        )
        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices:
            raise ProviderUnavailable("The chat endpoint returned an unexpected shape")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise ProviderUnavailable("The chat endpoint returned an unexpected shape")
        return content

    def health(self) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            payload = _request_json(
                f"{self.base_url}/models", headers=headers, timeout=min(self.timeout, 3.0)
            )
            items = payload.get("data") if isinstance(payload, dict) else None
            names = {str(item.get("id")) for item in (items or []) if isinstance(item, dict)}
            return {"ok": self.model in names, "reachable": True, "model_present": self.model in names}
        except ProviderUnavailable:
            return {"ok": False, "reachable": False, "model_present": False}


def parse_json_payload(text: str) -> Any:
    """Parse model JSON, stripping a code fence without trusting its content."""
    if not isinstance(text, str):
        raise ModelOutputError("The local model returned no JSON")
    value = text.strip()
    if value.startswith("```"):
        value = value[3:]
        if value.lstrip().startswith(("json", "JSON")):
            value = value.lstrip()[4:]
        if value.rstrip().endswith("```"):
            value = value.rstrip()[:-3]
    starts = [index for index in (value.find("{"), value.find("[")) if index >= 0]
    if not starts:
        raise ModelOutputError("The local model did not return a JSON object")
    start = min(starts)
    try:
        parsed, _ = json.JSONDecoder().raw_decode(value[start:])
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ModelOutputError("The local model returned invalid JSON") from exc
    if not isinstance(parsed, (dict, list)):
        raise ModelOutputError("The local model returned a scalar instead of a mapping")
    return parsed


class ModelGateway:
    """Resolve, persist, and use the embedding and chat providers."""

    def __init__(
        self,
        db: Database,
        config: Config,
        *,
        embedder: Embedder | None = None,
        chat: ChatProvider | None = None,
    ) -> None:
        self.db = db
        self.config = config
        self._embedder = embedder
        self._chat = chat
        self._spec: EmbeddingSpec | None = None
        self._initialized = False
        self._init_lock = threading.Lock()
        self._chat_error = ""
        self._reconfiguring = False
        self._memory_cache: OrderedDict[str, list[float]] = OrderedDict()
        self._memory_lock = threading.Lock()
        self._memory_limit = 1024
        self._cache_only_depth: ContextVar[int] = ContextVar(
            "atwintology_cache_only_depth", default=0
        )

    # -- setup ------------------------------------------------------------------

    def initialize(self, *, reconfigure: bool = False) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            self._reconfiguring = reconfigure
            if self._embedder is None:
                self._embedder = self._resolve_embedder(ignore_stored=reconfigure)
            self._spec = self._embedder.spec
            if self._spec.dim <= 0:
                vectors = self._embedder.embed(["atwintology dimension check"])
                if not vectors or not vectors[0]:
                    raise ProviderUnavailable("The embedding provider returned an empty vector")
                self._spec = self._embedder.spec
            if not reconfigure:
                self._persist_or_check_spec(self._spec)
            if self._chat is None:
                self._chat = self._resolve_chat()
            self._initialized = True

    def _resolve_embedder(self, *, ignore_stored: bool = False) -> Embedder:
        stored_provider = self.db.meta_get("embed_provider")
        stored_model = self.db.meta_get("embed_model")
        stored_dim = self.db.meta_get("embed_dim")
        requested_provider = self.config.embed_provider
        requested_model = self.config.embed_model
        if not ignore_stored and stored_provider and stored_model and stored_dim:
            if requested_provider not in ("auto", stored_provider):
                raise ConfigError(
                    "The stored embedding space does not match ATWINTOLOGY_EMBED_PROVIDER",
                    hint="Keep the stored provider or run: atwintology reindex --help",
                )
            if requested_model and requested_model != stored_model:
                raise ConfigError(
                    "The stored embedding space does not match ATWINTOLOGY_EMBED_MODEL",
                    hint="Keep the stored model or run: atwintology reindex --help",
                )
            return self._build_embedder(stored_provider, stored_model, int(stored_dim))
        if requested_provider == "hash":
            return self._hash_embedder(requested_model)
        if requested_provider == "ollama":
            model = requested_model or _pick_ollama_model(
                self.config.ollama_url, "embedding", self.config.embed_timeout
            )[0]
            return OllamaEmbedder(
                self.config.ollama_url, model, self.config.embed_timeout
            )
        if requested_provider == "openai":
            if not requested_model:
                raise ConfigError("ATWINTOLOGY_EMBED_MODEL is required for the openai embed provider")
            return OpenAIEmbedder(
                self.config.openai_url,
                requested_model,
                self.config.openai_key,
                self.config.embed_timeout,
            )
        # auto: prefer a local Ollama embedding model, otherwise the builtin hash.
        try:
            model = _pick_ollama_model(
                self.config.ollama_url, "embedding", self.config.embed_timeout
            )[0]
            return OllamaEmbedder(self.config.ollama_url, model, self.config.embed_timeout)
        except ProviderUnavailable:
            return self._hash_embedder(requested_model)

    def _hash_embedder(self, requested_model: str) -> HashEmbedder:
        if requested_model:
            prefix = "hash-"
            raw = requested_model[len(prefix):] if requested_model.startswith(prefix) else ""
            if not raw.isdigit():
                raise ConfigError("A hash embedding model must be named hash-<dim>")
            dim = int(raw)
            if not 64 <= dim <= 4096:
                raise ConfigError("Hash embedding dimensions must be between 64 and 4096")
            return HashEmbedder(dim)
        return HashEmbedder(self.config.hash_dim)

    def _build_embedder(self, provider: str, model: str, dim: int) -> Embedder:
        if provider == "hash":
            parsed = model[5:] if model.startswith("hash-") else ""
            expected = int(parsed) if parsed.isdigit() else dim
            return HashEmbedder(expected)
        if provider == "ollama":
            return OllamaEmbedder(self.config.ollama_url, model, self.config.embed_timeout, dim=dim)
        if provider == "openai":
            return OpenAIEmbedder(
                self.config.openai_url,
                model,
                self.config.openai_key,
                self.config.embed_timeout,
                dim=dim,
            )
        raise ConfigError(f"Unknown stored embedding provider: {provider}")

    def _persist_or_check_spec(self, spec: EmbeddingSpec) -> None:
        stored = (
            self.db.meta_get("embed_provider"),
            self.db.meta_get("embed_model"),
            self.db.meta_get("embed_dim"),
        )
        if all(stored):
            if stored != (spec.provider, spec.model, str(spec.dim)):
                raise ConfigError(
                    "The embedding provider returned a different vector space than the database stores",
                    hint="Run: atwintology reindex --help",
                )
            return
        if any(stored):
            raise ConfigError("The stored embedding metadata is incomplete")
        with self.db.transaction():
            self.db.meta_set("embed_provider", spec.provider)
            self.db.meta_set("embed_model", spec.model)
            self.db.meta_set("embed_dim", str(spec.dim))

    def _resolve_chat(self) -> ChatProvider | None:
        provider = self.config.llm_provider
        if provider == "none":
            return None
        if provider == "auto":
            try:
                model = _pick_ollama_model(
                    self.config.ollama_url, "chat", self.config.llm_timeout
                )[0]
            except ProviderUnavailable as exc:
                self._chat_error = str(exc)
                return None
            return OllamaChat(self.config.ollama_url, model, self.config.llm_timeout)
        if provider == "ollama":
            try:
                model = self.config.chat_model or _pick_ollama_model(
                    self.config.ollama_url, "chat", self.config.llm_timeout
                )[0]
            except ProviderUnavailable as exc:
                self._chat_error = str(exc)
                return None
            return OllamaChat(self.config.ollama_url, model, self.config.llm_timeout)
        if provider == "openai":
            if not self.config.chat_model:
                self._chat_error = "ATWINTOLOGY_CHAT_MODEL is required for the openai chat provider"
                return None
            return OpenAIChat(
                self.config.openai_url,
                self.config.chat_model,
                self.config.openai_key,
                self.config.llm_timeout,
            )
        self._chat_error = "Unknown chat provider"
        return None

    # -- embedding --------------------------------------------------------------

    def embed(
        self,
        texts: Sequence[str],
        *,
        kind: str = "text",
        write_cache: bool = True,
    ) -> list[list[float]]:
        self.initialize()
        if not texts:
            return []
        embedder, spec = self._embedder, self._spec
        if embedder is None or spec is None:
            raise ProviderUnavailable("The embedding provider is not initialized")
        self._assert_spec_current()
        values = [str(text) for text in texts]
        hashes = [hashlib.sha256(value.encode("utf-8")).hexdigest() for value in values]
        cached: dict[str, list[float]] = {}
        with self._memory_lock:
            for digest in hashes:
                key = f"{kind}:{digest}"
                vector = self._memory_cache.get(key)
                if vector is not None:
                    self._memory_cache.move_to_end(key)
                    cached[digest] = vector
        missing_db = [digest for digest in hashes if digest not in cached]
        if missing_db:
            cached.update(self._cache_lookup(missing_db, kind))
        missing_indices = [index for index, digest in enumerate(hashes) if digest not in cached]
        if missing_indices and self._cache_only_depth.get():
            raise _CacheMissInTransaction(
                "embedding cache miss during a write transaction; retry the batch"
            )
        if missing_indices:
            missing_texts = [values[index] for index in missing_indices]
            produced: list[list[float]] = []
            for start in range(0, len(missing_texts), 32):
                batch = missing_texts[start:start + 32]
                vectors = embedder.embed(batch)
                if len(vectors) != len(batch):
                    raise ProviderUnavailable("The embedding provider returned the wrong vector count")
                produced.extend(_normalize(vector) for vector in vectors)
            if len(produced) != len(missing_indices):
                raise ProviderUnavailable("The embedding provider returned the wrong vector count")
            for index, vector in zip(missing_indices, produced):
                if len(vector) != spec.dim:
                    raise ProviderUnavailable("The embedding provider changed vector dimensions")
                cached[hashes[index]] = vector
            if write_cache:
                self._cache_write(hashes, missing_indices, produced, kind)
        if cached:
            self._memory_store(kind, list(cached), [cached[key] for key in cached])
        return [cached[digest] for digest in hashes]

    @contextmanager
    def cache_only(self):
        """Refuse to call an embedding provider while a batch write is open."""
        token = self._cache_only_depth.set(self._cache_only_depth.get() + 1)
        try:
            yield
        finally:
            self._cache_only_depth.reset(token)

    def remember_embeddings(
        self,
        kind: str,
        texts: Sequence[str],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        """Persist vectors already produced by a prewarm pass."""
        values = [str(text) for text in texts]
        if len(values) != len(vectors):
            raise ValueError("texts and vectors must have the same length")
        if not values:
            return
        hashes = [hashlib.sha256(value.encode("utf-8")).hexdigest() for value in values]
        self._cache_write(hashes, list(range(len(values))), [list(v) for v in vectors], kind)

    def clear_memory_cache(self) -> None:
        with self._memory_lock:
            self._memory_cache.clear()

    def _memory_store(
        self, kind: str, hashes: Sequence[str], vectors: Sequence[Sequence[float]]
    ) -> None:
        with self._memory_lock:
            for digest, vector in zip(hashes, vectors):
                key = f"{kind}:{digest}"
                self._memory_cache[key] = list(vector)
                self._memory_cache.move_to_end(key)
            while len(self._memory_cache) > self._memory_limit:
                self._memory_cache.popitem(last=False)

    def embed_one(self, text: str, *, kind: str = "text") -> list[float]:
        return self.embed([text], kind=kind)[0]

    def _assert_spec_current(self) -> None:
        if self._reconfiguring or self._spec is None:
            return
        stored = (
            self.db.meta_get("embed_provider"),
            self.db.meta_get("embed_model"),
            self.db.meta_get("embed_dim"),
        )
        if all(stored) and stored != (
            self._spec.provider,
            self._spec.model,
            str(self._spec.dim),
        ):
            raise ConfigError(
                "The embedding space was reindexed; restart the service before writing again",
                hint="Restart the local service so it loads the new embedding space.",
            )

    def _cache_lookup(self, hashes: list[str], kind: str) -> dict[str, list[float]]:
        spec = self.spec
        found: dict[str, list[float]] = {}
        unique = list(dict.fromkeys(hashes))
        for start in range(0, len(unique), 200):
            batch = unique[start:start + 200]
            placeholders = ",".join("?" for _ in batch)
            rows = self.db.connection().execute(
                "SELECT sha256, vector, dim FROM embedding_cache "
                "WHERE provider = ? AND model = ? AND kind = ? "
                f"AND sha256 IN ({placeholders})",
                (spec.provider, spec.model, kind, *batch),
            ).fetchall()
            for row in rows:
                if int(row["dim"]) != spec.dim:
                    continue
                vector = np.frombuffer(row["vector"], dtype=np.float32).tolist()
                found[str(row["sha256"])] = vector
        return found

    def _cache_write(
        self,
        hashes: list[str],
        indices: list[int],
        vectors: list[list[float]],
        kind: str,
    ) -> None:
        spec = self.spec
        now = int(time.time() * 1000)
        rows = []
        for index, vector in zip(indices, vectors):
            blob = np.asarray(vector, dtype=np.float32).tobytes()
            rows.append(
                (
                    spec.provider,
                    spec.model,
                    kind,
                    hashes[index],
                    spec.dim,
                    blob,
                    now,
                )
            )
        def write(conn) -> None:
            conn.executemany(
                "INSERT OR REPLACE INTO embedding_cache "
                "(provider, model, kind, sha256, dim, vector, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

        if self.db.in_transaction():
            write(self.db.connection())
        else:
            with self.db.transaction() as conn:
                write(conn)

    # -- generation -------------------------------------------------------------

    def generate_json(self, system: str, user: str, *, max_tokens: int = 512) -> Any:
        self.initialize()
        if self._chat is None:
            raise ProviderUnavailable(
                self._chat_error or "No local chat model is configured",
                hint="Install a local chat model or set ATWINTOLOGY_LLM_PROVIDER=none.",
            )
        raw = self._chat.generate(system, user, max_tokens=max_tokens)
        return parse_json_payload(raw)

    # -- status -----------------------------------------------------------------

    @property
    def spec(self) -> EmbeddingSpec:
        self.initialize()
        spec = self._spec
        if spec is None:
            raise ProviderUnavailable("The embedding provider is not initialized")
        return spec

    @property
    def has_chat(self) -> bool:
        self.initialize()
        return self._chat is not None

    @property
    def chat_model(self) -> str | None:
        self.initialize()
        return self._chat.model if self._chat is not None else None

    @property
    def chat_error(self) -> str:
        self.initialize()
        return self._chat_error

    def status(self, *, probe: bool = False) -> dict[str, Any]:
        spec = self.spec
        embedding: dict[str, Any] = {
            "provider": spec.provider,
            "model": spec.model,
            "dim": spec.dim,
            "builtin": spec.builtin,
        }
        chat: dict[str, Any] = {
            "provider": self._chat.provider if self._chat is not None else None,
            "model": self._chat.model if self._chat is not None else None,
            "error": self._chat_error or None,
        }
        if probe:
            health = getattr(self._embedder, "health", None)
            embedding["health"] = health() if health else {"ok": True, "reachable": True}
            chat_health = getattr(self._chat, "health", None) if self._chat else None
            chat["health"] = chat_health() if chat_health else chat["error"] or "not configured"
        return {"embedding": embedding, "chat": chat}
