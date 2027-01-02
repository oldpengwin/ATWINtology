"""Local HTTP API and static UI server.

Loopback by default. With a master token configured, every API call requires
either that token or a scoped credential; agent credentials can write only
their own model lane. Browser writes are same-origin or allowlisted.
"""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import sqlite3
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__
from .errors import (
    AtwintologyError,
    AuthError,
    BusyError,
    ForbiddenError,
    NotFoundError,
    PayloadTooLarge,
    ValidationError,
)
from .lexicon import Principal
from .app import Runtime

LOG = logging.getLogger(__name__)
WEB_ROOT = Path(__file__).resolve().parent / "web"
API_PREFIX = "/api/v1"
BATCH_LIMIT = 100

_SERVE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, runtime: Runtime, address: tuple[str, int]) -> None:
        self.runtime = runtime
        self.translate_semaphore = threading.BoundedSemaphore(4)
        super().__init__(address, ApiHandler)


class ApiHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ATWINtology"
    sys_version = ""

    # -- basic plumbing ---------------------------------------------------------

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        LOG.debug("http %s", format % args)

    def _runtime(self) -> Runtime:
        return self.server.runtime  # type: ignore[attr-defined]

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        # Any error response while a declared body is still on the socket must
        # close the connection: HTTP/1.1 keep-alive would parse that body as a
        # second request (the request-smuggling path).
        if status >= 400 and not getattr(self, "_body_consumed", False) and self._has_declared_body():
            self.close_connection = True
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._common_headers()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _send_error_json(self, error: AtwintologyError) -> None:
        self._send_json(error.status, {"error": error.public()})

    def _common_headers(self) -> None:
        for key, value in _SERVE_HEADERS.items():
            self.send_header(key, value)
        origin = self.headers.get("Origin")
        if origin and self._cors_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Authorization, Content-Type, Idempotency-Key, X-Atwin-Agent-Id",
            )
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")

    def _send_bytes(
        self,
        status: int,
        raw: bytes,
        content_type: str,
        *,
        cache: str = "no-cache",
        csp: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", cache)
        self._common_headers()
        if csp:
            self.send_header("Content-Security-Policy", _CSP)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _send_text(self, status: int, text: str, content_type: str = "text/plain; charset=utf-8") -> None:
        self._send_bytes(status, text.encode("utf-8"), content_type)

    # -- security gates ---------------------------------------------------------

    def _host_allowed(self) -> bool:
        runtime = self._runtime()
        host_header = self.headers.get("Host")
        if not host_header:
            return True
        try:
            host = (urlsplit(f"//{host_header}").hostname or "").lower()
        except ValueError:
            return False
        allowed = {
            "127.0.0.1",
            "localhost",
            "::1",
        }
        if runtime.config.host not in {"0.0.0.0", "::"}:
            allowed.add(runtime.config.host.lower())
        for origin in runtime.config.allowed_origins:
            try:
                allowed.add((urlsplit(origin).hostname or "").lower())
            except ValueError:
                continue
        return host in allowed

    def _request_scheme(self) -> str:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",", 1)[0].strip().lower()
        return "https" if proto == "https" else "http"

    def _cors_allowed(self, origin: str) -> bool:
        # Allowlisted origins receive ACAO + Authorization access; keep
        # ATWINTOLOGY_ALLOWED_ORIGINS restricted to trusted local frontends.
        runtime = self._runtime()
        if origin in runtime.config.allowed_origins:
            return True
        host_header = self.headers.get("Host", "")
        return _same_host(origin, host_header, scheme=self._request_scheme())

    def _same_origin_for_write(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        runtime = self._runtime()
        return origin in runtime.config.allowed_origins or _same_host(
            origin, self.headers.get("Host", ""), scheme=self._request_scheme()
        )

    def _agent_client(self) -> str | None:
        return self.headers.get("X-Atwin-Agent-Id")

    def _require_agent_sync(self, owner: str, principal: Principal | None) -> None:
        self._runtime().service.require_agent_sync(
            owner=owner, principal=principal, client_id=self._agent_client()
        )

    def _authenticate(self) -> Principal | None:
        runtime = self._runtime()
        header = self.headers.get("Authorization")
        if header is not None:
            if not header.lower().startswith("bearer "):
                raise AuthError("The Authorization header must use Bearer")
            token = header[7:].strip()
            principal = runtime.service.authenticate(token)
            if principal is None:
                raise AuthError("That credential is not valid")
            return principal
        if runtime.config.token:
            raise AuthError("Authentication is required")
        return None

    def _content_length(self) -> int | None:
        values = self.headers.get_all("Content-Length") or []
        if not values:
            return None
        parsed: list[int] = []
        for value in values:
            for piece in value.split(","):
                piece = piece.strip()
                if not piece.isascii() or not piece.isdigit():
                    self.close_connection = True
                    raise ValidationError("Content-Length is invalid")
                try:
                    parsed.append(int(piece))
                except ValueError as exc:
                    self.close_connection = True
                    raise ValidationError("Content-Length is invalid") from exc
        if len(parsed) != 1:
            self.close_connection = True
            raise ValidationError("Multiple Content-Length values are not allowed")
        return parsed[0]

    def _has_declared_body(self) -> bool:
        if self.headers.get("Transfer-Encoding") is not None:
            return True
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            return False
        try:
            return int(length_header) > 0
        except ValueError:
            return True

    def _enforce_origin(self) -> None:
        if self.command in {"POST", "DELETE"} and not self._same_origin_for_write():
            raise ForbiddenError("Cross-origin writes are not allowed")
        if self.command == "OPTIONS":
            origin = self.headers.get("Origin")
            if origin and not self._cors_allowed(origin):
                raise ForbiddenError("That origin is not allowed")

    def _read_json(self) -> dict[str, Any]:
        content_type = self.headers.get("Content-Type", "")
        if content_type.split(";", 1)[0].strip().lower() != "application/json":
            raise ValidationError("Content-Type must be application/json")
        length = self._content_length()
        if length is None:
            raise ValidationError("Content-Length is required")
        runtime = self._runtime()
        limit = runtime.config.max_body_bytes
        if length < 1:
            raise ValidationError("Request body is empty")
        if length > limit:
            self.close_connection = True
            raise PayloadTooLarge(
                "Request body is too large",
                hint=f"The limit is {limit} bytes.",
            )
        raw = self.rfile.read(length)
        self._body_consumed = True
        if len(raw) != length:
            raise ValidationError("Request body ended early")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise ValidationError("Request body is not valid UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise ValidationError("The request body must be a JSON object")
        return payload

    # -- dispatch ---------------------------------------------------------------

    def do_OPTIONS(self) -> None:
        try:
            if not self._host_allowed():
                raise ForbiddenError("This host is not allowed")
            self._content_length()
            self._enforce_origin()
            if self._has_declared_body():
                # A 204 carries no read of the request body. Leave the socket
                # open and HTTP/1.1 parses the body as the next request.
                self.close_connection = True
            self.send_response(HTTPStatus.NO_CONTENT)
            self._common_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()
        except AtwintologyError as error:
            if self._has_declared_body():
                self.close_connection = True
            self._send_error_json(error)

    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        self._handle("HEAD")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def _handle(self, method: str) -> None:
        started = time.monotonic()
        status = 500
        # An error raised before _read_json leaves the declared body on the
        # socket. Under HTTP/1.1 keep-alive the bytes would be parsed as the
        # next request; close instead of attempting to resynchronise.
        self._body_consumed = False
        self._declared_body = False
        try:
            if self.headers.get("Transfer-Encoding") is not None:
                self.close_connection = True
                raise ValidationError("Transfer-Encoding is not supported")
            self._declared_body = self._has_declared_body()
            if not self._host_allowed():
                raise ForbiddenError("This host is not allowed")
            self._content_length()
            if method in {"GET", "HEAD", "DELETE"} and self._declared_body:
                self.close_connection = True
            try:
                split = urlsplit(self.path)
            except ValueError as exc:
                raise ValidationError("The request target is invalid") from exc
            path = unquote(split.path)
            query = parse_qs(split.query, keep_blank_values=True)
            if path.startswith(API_PREFIX):
                self._enforce_origin()
                status = self._handle_api("GET" if method == "HEAD" else method, path, query)
            elif method in {"GET", "HEAD"}:
                status = self._handle_static(path)
            else:
                raise NotFoundError("Route not found")
        except AtwintologyError as error:
            if not self._body_consumed and self._declared_body:
                self.close_connection = True
            self._send_error_json(error)
            status = error.status
        except (ConnectionResetError, BrokenPipeError):
            status = 499
        except sqlite3.Error:
            LOG.exception("storage error")
            self._send_json(
                500,
                {
                    "error": {
                        "code": "storage_error",
                        "message": "The storage layer failed",
                        "hint": "Run the doctor command and check the data directory.",
                    }
                },
            )
            status = 500
        except Exception:  # noqa: BLE001
            LOG.exception("unhandled API error")
            self._send_json(
                500,
                {
                    "error": {
                        "code": "internal_error",
                        "message": "The request could not be completed",
                        "hint": "Check the local logs or retry the request.",
                    }
                },
            )
            status = 500
        finally:
            if self._declared_body and not self._body_consumed:
                self.close_connection = True
            try:
                request_path = urlsplit(self.path).path
            except ValueError:
                request_path = "<invalid>"
            LOG.info(
                "%s %s -> %s in %.1fms",
                method,
                request_path,
                status,
                (time.monotonic() - started) * 1000,
            )

    def _handle_static(self, path: str) -> int:
        if path in {"", "/"}:
            relative = "index.html"
        else:
            relative = path.lstrip("/")
        if ".." in relative or relative.startswith("/") or "\\" in relative:
            raise NotFoundError("File not found")
        target = (WEB_ROOT / relative).resolve()
        try:
            target.relative_to(WEB_ROOT.resolve())
        except ValueError as exc:
            raise NotFoundError("File not found") from exc
        if not target.is_file():
            raise NotFoundError("File not found")
        raw = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        elif target.suffix in {".js", ".mjs"}:
            content_type = "text/javascript; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif target.suffix == ".svg":
            content_type = "image/svg+xml"
        self._send_bytes(
            200,
            raw,
            content_type,
            cache="no-cache" if target.suffix in {".html", ".js", ".css"} else "public, max-age=3600",
            csp=target.suffix in {".html", ".svg"},
        )
        return 200

    # -- API routing ------------------------------------------------------------

    def _handle_api(self, method: str, path: str, query: dict[str, list[str]]) -> int:
        runtime = self._runtime()
        if path == f"{API_PREFIX}/health" and method == "GET":
            auth_required = bool(runtime.config.token)
            payload: dict[str, Any] = {
                "ok": True,
                "name": "ATWINtology",
                "auth_required": auth_required,
                "semantics_available": bool(runtime.semantics.available),
                "governance": runtime.config.governance,
            }
            if not auth_required:
                payload["version"] = __version__
            else:
                try:
                    if self._authenticate() is not None:
                        payload["version"] = __version__
                except AuthError:
                    pass
            self._send_json(200, payload)
            return 200
        principal = self._authenticate()
        if method == "GET":
            return self._get(path, query, principal)
        if method == "POST":
            return self._post(path, principal)
        if method == "DELETE":
            return self._delete(path, principal)
        raise NotFoundError("Route not found")

    def _get(self, path: str, query: dict[str, list[str]], principal: Principal | None) -> int:
        runtime = self._runtime()
        if path == f"{API_PREFIX}/me":
            self._send_json(
                200,
                {
                    "auth_required": bool(runtime.config.token),
                    "authenticated": principal is not None,
                    "kind": principal.kind if principal is not None else "open",
                    "owner_id": principal.owner_id if principal is not None else None,
                    "model": principal.model if principal is not None else None,
                },
            )
            return 200
        if path == f"{API_PREFIX}/status":
            data: Any
            if principal is not None and not principal.is_master:
                data = runtime.service.status(owner_id=principal.owner_id)
            else:
                data = runtime.service.status()
            self._send_json(200, data)
            return 200
        if path.startswith(f"{API_PREFIX}/queue/"):
            inbox_id = unquote(path[len(f"{API_PREFIX}/queue/") :])
            self._send_json(
                200, runtime.service.inbox_item(inbox_id, principal=principal)
            )
            return 200
        if path == f"{API_PREFIX}/queue":
            owner = _optional(query, "owner")
            if principal is not None and not principal.is_master:
                if owner and owner.strip().lower() != principal.owner_id:
                    raise ForbiddenError("This credential can only read its own owner's queue")
                owner_id = principal.owner_id
            else:
                owner_id = owner
            if owner_id:
                _require_owner_read(principal, owner_id)
            self._send_json(200, runtime.service.queue_status(owner_id=owner_id))
            return 200
        if path == f"{API_PREFIX}/owners":
            owners = runtime.service.list_owners()
            if principal is not None and not principal.is_master:
                owners = [item for item in owners if item["id"] == principal.owner_id]
            self._send_json(200, {"owners": owners})
            return 200
        if path == f"{API_PREFIX}/lexicons":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            self._send_json(
                200,
                {
                    "lexicons": runtime.service.list_lexicons(owner, principal=principal)
                },
            )
            return 200
        if path == f"{API_PREFIX}/overview":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            data = runtime.retrieval.overview(
                owner,
                scope=_scope(query),
                model=_model(query),
            )
            self._send_json(200, data)
            return 200
        if path == f"{API_PREFIX}/terms":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            data = runtime.retrieval.browse(
                owner,
                scope=_scope(query),
                model=_model(query),
                query=_optional(query, "q"),
                sort=_optional(query, "sort") or "usage",
                limit=_int_query(query, "limit", 50),
                offset=_int_query(query, "offset", 0),
            )
            self._send_json(200, data)
            return 200
        if path == f"{API_PREFIX}/term":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            term = _required(query, "term")
            data = runtime.retrieval.detail(
                owner,
                scope=_scope(query),
                model=_model(query),
                term=term,
            )
            self._send_json(200, data)
            return 200
        if path == f"{API_PREFIX}/observations":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            data = runtime.retrieval.observations(
                owner,
                scope=_scope(query),
                model=_model(query),
                limit=_int_query(query, "limit", 8),
            )
            self._send_json(200, {"observations": data})
            return 200
        if path == f"{API_PREFIX}/grid":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            data = runtime.retrieval.grid(
                owner,
                scope=_scope(query),
                model=_model(query),
            )
            self._send_json(200, data)
            return 200
        if path == f"{API_PREFIX}/clarifications":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            data = runtime.service.list_clarifications(
                owner,
                status=_optional(query, "status") or "open",
                limit=_int_query(query, "limit", 50),
                principal=principal,
            )
            self._send_json(200, {"clarifications": data})
            return 200
        if path == f"{API_PREFIX}/credentials":
            owner = _required(query, "owner")
            if principal is not None and not principal.is_master:
                if principal.owner_id != owner:
                    raise ForbiddenError("This credential belongs to another owner")
            data = runtime.service.list_credentials(owner)
            if principal is not None and not principal.is_master:
                data = [item for item in data if item["id"] == principal.credential_id]
            self._send_json(200, {"credentials": data})
            return 200
        if path == f"{API_PREFIX}/language/updates":
            owner = _language_owner(query, principal)
            since_raw = _optional(query, "since")
            since = None
            if since_raw is not None:
                try:
                    since = int(since_raw)
                except ValueError as exc:
                    raise ValidationError("query parameter 'since' must be an integer") from exc
            data = runtime.service.language_updates(
                owner=owner,
                principal=principal,
                since=since,
                client_id=_optional(query, "client"),
                limit=_int_query(query, "limit", 100),
            )
            self._send_json(200, data)
            return 200
        if path == f"{API_PREFIX}/resume":
            owner = _language_owner(query, principal)
            since_raw = _optional(query, "since")
            since = None
            if since_raw is not None:
                try:
                    since = int(since_raw)
                except ValueError as exc:
                    raise ValidationError("since must be an integer") from exc
            scope = _optional(query, "scope") or "collated"
            data = runtime.retrieval.resume(
                owner,
                principal=principal,
                client_id=self._agent_client(),
                since=since,
                limit=_int_query(query, "limit", 200),
                scope=scope,
                model=_model(query),
                term_limit=_int_query(query, "term_limit", 500),
                term_offset=_int_query(query, "term_offset", 0),
                semantics_available=bool(runtime.semantics.available),
            )
            self._send_json(200, data)
            return 200
        if path == f"{API_PREFIX}/language/agents":
            owner = _language_owner(query, principal)
            self._send_json(
                200, runtime.service.language_agents(owner=owner, principal=principal)
            )
            return 200
        if path == f"{API_PREFIX}/lead":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            self._send_json(200, runtime.service.lead_model(owner))
            return 200
        if path == f"{API_PREFIX}/taxonomy":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            self._send_json(
                200, runtime.taxonomy.list_classes(owner, principal=principal)
            )
            return 200
        if path == f"{API_PREFIX}/ontology":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            if not runtime.semantics.available:
                data = runtime.semantics.status()
                data["owner"] = owner
                self._send_json(200, data)
                return 200
            data = runtime.semantics.describe(owner)
            data["enabled"] = True
            self._send_json(200, data)
            return 200
        if path == f"{API_PREFIX}/ontology/validate":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            self._send_json(
                200,
                runtime.semantics.validate(
                    owner,
                    include_occurrences=_flag_query(query, "occurrences", False),
                ),
            )
            return 200
        if path == f"{API_PREFIX}/ontology/export":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            exported = runtime.semantics.export(
                owner,
                _optional(query, "format") or "turtle",
                include_occurrences=_flag_query(query, "occurrences", True),
            )
            self._send_text(200, exported["text"], exported["media_type"])
            return 200
        if path == f"{API_PREFIX}/ontology/mappings":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            self._send_text(
                200,
                runtime.semantics.mappings(),
                "text/turtle; charset=utf-8",
            )
            return 200
        if path == f"{API_PREFIX}/approvals":
            owner = _required(query, "owner")
            _require_owner_read(principal, owner)
            sense_id = None
            raw_sense = _optional(query, "sense_id")
            if raw_sense is not None:
                try:
                    sense_id = int(raw_sense)
                except ValueError as exc:
                    raise ValidationError(
                        "query parameter 'sense_id' must be an integer"
                    ) from exc
            self._send_json(
                200,
                {
                    "approvals": runtime.service.list_approvals(
                        owner,
                        sense_id=sense_id,
                        limit=_int_query(query, "limit", 100),
                        principal=principal,
                    )
                },
            )
            return 200
        raise NotFoundError("Route not found")

    def _post(self, path: str, principal: Principal | None) -> int:
        runtime = self._runtime()
        if path == f"{API_PREFIX}/owners":
            if principal is not None and not principal.is_master:
                raise ForbiddenError("Only the master credential may create an owner")
            body = self._read_json()
            result = runtime.service.create_owner(
                _required_body(body, "owner"),
                label=body.get("label"),
                principal=principal,
            )
            self._send_json(201, result)
            return 201
        if path == f"{API_PREFIX}/demo":
            if principal is not None and not principal.is_master:
                raise ForbiddenError("Only the master credential may seed the demo")
            body = self._read_json()
            from .demo import seed_demo

            result = seed_demo(
                runtime,
                owner=str(body.get("owner") or "demo"),
                reset=bool(body.get("reset", False)),
            )
            self._send_json(201, result)
            return 201
        if path == f"{API_PREFIX}/ingest":
            body = self._read_json()
            return self._ingest(body, principal)
        if path == f"{API_PREFIX}/define":
            body = self._read_json()
            return self._define(body, principal)
        if path == f"{API_PREFIX}/lead":
            body = self._read_json()
            owner = _body_owner(body, principal)
            result = runtime.service.set_lead_model(
                owner=owner,
                model=body.get("model"),
                principal=principal,
            )
            self._send_json(200, result)
            return 200
        if path == f"{API_PREFIX}/handoff":
            body = self._read_json()
            owner = _body_owner(body, principal)
            result = runtime.service.create_handoff(
                owner=owner,
                state=_required_body(body, "state"),
                principal=principal,
                client_id=self._agent_client() or body.get("client_id"),
                note=body.get("note"),
            )
            self._send_json(201, result)
            return 201
        if path == f"{API_PREFIX}/language/ack":
            body = self._read_json()
            owner = _body_owner(body, principal)
            _require_owner_read(principal, owner)
            result = runtime.service.language_ack(
                owner=owner,
                cursor=_required_body(body, "cursor"),
                principal=principal,
                client_id=body.get("client_id") or self._agent_client(),
            )
            self._send_json(200, result)
            return 200
        if path == f"{API_PREFIX}/language/act":
            body = self._read_json()
            owner = _body_owner(body, principal)
            _require_owner_read(principal, owner)
            result = runtime.service.language_act(
                owner=owner,
                term=_required_body(body, "term"),
                act=_required_body(body, "act"),
                principal=principal,
                sense_id=body.get("sense_id"),
                text=body.get("text"),
                to=body.get("to"),
                reply_to=body.get("reply_to"),
                request_key=self.headers.get("Idempotency-Key") or body.get("request_id"),
                client_id=self._agent_client(),
            )
            self._send_json(201, result)
            return 201
        if path == f"{API_PREFIX}/language/prune":
            if principal is not None and not principal.is_master:
                raise ForbiddenError("Only the master credential may prune language history")
            body = self._read_json()
            result = runtime.service.language_prune(
                owner=_required_body(body, "owner"), keep=body.get("keep", 10_000)
            )
            self._send_json(200, result)
            return 200
        if path in {
            f"{API_PREFIX}/taxonomy/classes",
            f"{API_PREFIX}/taxonomy/assign",
            f"{API_PREFIX}/taxonomy/unassign",
            f"{API_PREFIX}/taxonomy/classes/delete",
        }:
            body = self._read_json()
            owner = _body_owner(body, principal)
            if path == f"{API_PREFIX}/taxonomy/classes":
                result = runtime.taxonomy.create_class(
                    owner,
                    _required_body(body, "name"),
                    parent=body.get("parent"),
                    description=body.get("description"),
                    principal=principal,
                    client_id=self._agent_client(),
                )
                self._send_json(201, result)
                return 201
            if path == f"{API_PREFIX}/taxonomy/classes/delete":
                result = runtime.taxonomy.delete_class(
                    owner,
                    _required_body(body, "class_id"),
                    principal=principal,
                    client_id=self._agent_client(),
                )
                self._send_json(200, result)
                return 200
            class_ref = body.get("class", body.get("class_id"))
            if class_ref in (None, ""):
                raise ValidationError("body field 'class' is required")
            sense_id = body.get("sense_id")
            if path == f"{API_PREFIX}/taxonomy/unassign":
                if sense_id is None:
                    raise ValidationError("body field 'sense_id' is required")
                result = runtime.taxonomy.unassign_sense(
                    owner,
                    sense_id,
                    class_ref,
                    principal=principal,
                    client_id=self._agent_client(),
                )
                self._send_json(200, result)
                return 200
            term = body.get("term")
            if term in (None, "") and sense_id is None:
                raise ValidationError("body field 'term' or 'sense_id' is required")
            scope = body.get("scope") or (
                "agent" if principal is not None and principal.kind == "agent" else "human"
            )
            model = body.get("model")
            if principal is not None and principal.kind == "agent":
                scope = "agent"
                if model not in (None, "", principal.model):
                    raise ForbiddenError("An agent credential cannot classify another model's lane")
                model = principal.model
            result = runtime.taxonomy.assign_term(
                owner,
                term,
                class_ref,
                scope=scope,
                model=model,
                sense_id=sense_id,
                principal=principal,
                source=body.get("source"),
                confidence=body.get("confidence"),
                client_id=self._agent_client(),
            )
            self._send_json(200, result)
            return 200
        if path == f"{API_PREFIX}/ontology/sparql":
            body = self._read_json()
            owner = _body_owner(body, principal)
            _require_owner_read(principal, owner)
            infer = body.get("infer", True)
            if not isinstance(infer, bool):
                raise ValidationError("infer must be a boolean")
            result = runtime.semantics.query(
                owner,
                _required_body(body, "query"),
                limit=body.get("limit", 200),
                infer=infer,
            )
            self._send_json(200, result)
            return 200
        if path == f"{API_PREFIX}/approve":
            body = self._read_json()
            owner = _body_owner(body, principal)
            _require_owner_read(principal, owner)
            withdraw = body.get("withdraw", False)
            if not isinstance(withdraw, bool):
                raise ValidationError("withdraw must be a boolean")
            result = runtime.service.approve(
                owner=owner,
                sense_id=_required_body(body, "sense_id"),
                revision_id=body.get("revision_id"),
                withdraw=withdraw,
                note=body.get("note"),
                principal=principal,
            )
            self._send_json(200, result)
            return 200
        if path == f"{API_PREFIX}/translate":
            body = self._read_json()
            source_owner = _required_body(body, "source_owner")
            target_owner = _required_body(body, "target_owner")
            _require_owner_read(principal, source_owner)
            _require_owner_read(principal, target_owner)
            sem = self.server.translate_semaphore  # type: ignore[attr-defined]
            if not sem.acquire(timeout=2.0):
                raise BusyError("Translation service is busy; retry shortly")
            try:
                result = runtime.translation.translate(
                    _required_body(body, "text"),
                    source_owner=source_owner,
                    target_owner=target_owner,
                    source_scope=_body_choice(body, "source_scope", "human"),
                    target_scope=_body_choice(body, "target_scope", "human"),
                    source_model=body.get("source_model"),
                    target_model=body.get("target_model"),
                )
            finally:
                sem.release()
            self._send_json(200, result)
            return 200
        if path.startswith(f"{API_PREFIX}/clarifications/"):
            clarification_id = _path_int(path)
            body = self._read_json()
            result = runtime.service.answer_clarification(
                clarification_id,
                resolution=_required_body(body, "resolution"),
                note=body.get("note"),
                principal=principal,
                client_id=self._agent_client(),
            )
            self._send_json(200, result)
            return 200
        if path == f"{API_PREFIX}/credentials":
            if principal is not None and not principal.is_master:
                raise ForbiddenError("Only the master credential may create credentials")
            body = self._read_json()
            result = runtime.service.create_credential(
                _required_body(body, "owner"),
                kind=str(body.get("kind") or "agent"),
                model=body.get("model"),
                label=str(body.get("label") or ""),
                principal=principal,
            )
            self._send_json(201, result)
            return 201
        raise NotFoundError("Route not found")

    def _delete(self, path: str, principal: Principal | None) -> int:
        runtime = self._runtime()
        if path.startswith(f"{API_PREFIX}/credentials/"):
            if principal is not None and not principal.is_master:
                raise ForbiddenError("Only the master credential may revoke credentials")
            credential_id = unquote(path[len(f"{API_PREFIX}/credentials/"):])
            if not credential_id:
                raise NotFoundError("Credential not found")
            runtime.service.revoke_credential(credential_id)
            self._send_json(200, {"revoked": credential_id})
            return 200
        raise NotFoundError("Route not found")

    # -- mutations --------------------------------------------------------------

    def _ingest(self, body: dict[str, Any], principal: Principal | None) -> int:
        runtime = self._runtime()
        if body.get("async") is True:
            if "observations" in body:
                observations = body["observations"]
                if not isinstance(observations, list) or not observations:
                    raise ValidationError("observations must be a non-empty list")
                if len(observations) > BATCH_LIMIT:
                    raise ValidationError(
                        f"a batch may contain at most {BATCH_LIMIT} observations"
                    )
                queued = []
                batch_key = self.headers.get("Idempotency-Key")
                for index, item in enumerate(observations):
                    if not isinstance(item, dict):
                        queued.append(
                            {
                                "index": index,
                                "ok": False,
                                "error": {
                                    "code": "invalid_request",
                                    "message": "each observation must be an object",
                                },
                            }
                        )
                        continue
                    try:
                        prepared = _prepare_ingest(item, principal)
                        self._require_agent_sync(prepared["owner"], principal)
                        request_key = item.get("request_id")
                        if not request_key and batch_key:
                            request_key = "batch:" + hashlib.sha256(
                                f"{batch_key}:{index}".encode("utf-8")
                            ).hexdigest()[:40]
                        result = runtime.service.enqueue_ingest(
                            **prepared,
                            request_key=request_key,
                        )
                    except AtwintologyError as error:
                        queued.append({"index": index, "ok": False, "error": error.public()})
                    else:
                        queued.append({"index": index, "ok": True, "queued": result})
                self._send_json(202, {"results": queued})
                return 202
            request_key = self.headers.get("Idempotency-Key") or body.get("request_id")
            prepared = _prepare_ingest(body, principal)
            self._require_agent_sync(prepared["owner"], principal)
            result = runtime.service.enqueue_ingest(**prepared, request_key=request_key)
            self._send_json(202, {"queued": result})
            return 202
        if "observations" in body:
            observations = body["observations"]
            if not isinstance(observations, list) or not observations:
                raise ValidationError("observations must be a non-empty list")
            if len(observations) > BATCH_LIMIT:
                raise ValidationError(f"a batch may contain at most {BATCH_LIMIT} observations")
            results = []
            for index, item in enumerate(observations):
                if not isinstance(item, dict):
                    results.append(
                        {
                            "index": index,
                            "ok": False,
                            "error": {
                                "code": "invalid_request",
                                "message": "each observation must be an object",
                            },
                        }
                    )
                    continue
                try:
                    prepared = _prepare_ingest(item, principal)
                    self._require_agent_sync(prepared["owner"], principal)
                    result = runtime.service.ingest(**prepared)
                except AtwintologyError as error:
                    results.append({"index": index, "ok": False, "error": error.public()})
                else:
                    results.append({"index": index, "ok": True, "result": result})
            self._send_json(200, {"results": results})
            return 200
        prepared = _prepare_ingest(body, principal)
        self._require_agent_sync(prepared["owner"], principal)
        result = runtime.service.ingest(**prepared)
        self._send_json(201, result)
        return 201

    def _define(self, body: dict[str, Any], principal: Principal | None) -> int:
        runtime = self._runtime()
        prepared = _prepare_define(body, principal)
        self._require_agent_sync(prepared["owner"], principal)
        result = runtime.service.define(**prepared)
        self._send_json(201, result)
        return 201

    # -- error helpers ---------------------------------------------------------

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:  # noqa: D401
        error = _http_error(code, message)
        try:
            self._send_json(error.status, {"error": error.public()})
        except Exception:  # noqa: BLE001
            self.close_connection = True


def make_server(runtime: Runtime) -> ApiServer:
    return ApiServer(runtime, (runtime.config.host, runtime.config.port))


# -- pure helpers ---------------------------------------------------------------


def _same_host(origin: str, host_header: str, scheme: str = "http") -> bool:
    if not origin or not host_header:
        return False
    try:
        parsed = urlsplit(origin)
        if parsed.scheme.lower() != scheme.lower():
            return False
        origin_host = (parsed.hostname or "").lower()
        origin_port = parsed.port
        host_parts = urlsplit(f"//{host_header}")
        host = (host_parts.hostname or "").lower()
        host_port = host_parts.port
    except ValueError:
        return False
    if origin_host != host:
        return False
    default_port = 443 if scheme.lower() == "https" else 80
    if (origin_port or default_port) != (host_port or default_port):
        return False
    return True


def _http_error(code: int, message: str | None) -> AtwintologyError:
    status = int(code)
    if status == 400:
        return ValidationError(message or "Bad request")
    if status == 401:
        return AuthError(message or "Authentication required")
    if status == 403:
        return ForbiddenError(message or "Forbidden")
    if status == 404:
        return NotFoundError(message or "Not found")
    if status == 413:
        return PayloadTooLarge(message or "Request too large")
    if status == 414:
        error = AtwintologyError(message or "URI too long")
        error.code = "uri_too_long"
        error.status = 414
        return error
    return AtwintologyError(message or "Request failed")


def _path_int(path: str) -> int:
    tail = path.rsplit("/", 1)[-1]
    if not tail.isascii() or not tail.isdigit():
        raise NotFoundError("Resource not found")
    try:
        return int(tail)
    except ValueError as exc:
        raise NotFoundError("Resource not found") from exc


def _require_owner_read(principal: Principal | None, owner: str) -> None:
    if principal is None or principal.is_master:
        return
    if principal.owner_id != str(owner).strip().lower():
        raise ForbiddenError("This credential can only read its own owner's lexicons")


def _required(query: dict[str, list[str]], name: str) -> str:
    value = query.get(name)
    if not value or not value[0].strip():
        raise ValidationError(f"query parameter '{name}' is required")
    return value[0].strip()


def _optional(query: dict[str, list[str]], name: str) -> str | None:
    value = query.get(name)
    if not value:
        return None
    return value[0].strip() or None


def _int_query(query: dict[str, list[str]], name: str, default: int) -> int:
    raw = _optional(query, name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValidationError(f"query parameter '{name}' must be an integer") from exc


def _flag_query(query: dict[str, list[str]], name: str, default: bool) -> bool:
    raw = _optional(query, name)
    if raw is None:
        return default
    value = raw.lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValidationError(f"query parameter '{name}' must be true or false")


def _scope(query: dict[str, list[str]]) -> str:
    return _optional(query, "scope") or "human"


def _model(query: dict[str, list[str]]) -> str | None:
    value = _optional(query, "model")
    return value or None


def _language_owner(query: dict[str, list[str]], principal: Principal | None) -> str:
    owner = _optional(query, "owner")
    if owner is None:
        if principal is not None and principal.owner_id:
            owner = principal.owner_id
        else:
            raise ValidationError("query parameter 'owner' is required")
    _require_owner_read(principal, owner)
    return owner


def _body_owner(body: dict[str, Any], principal: Principal | None) -> str:
    owner = body.get("owner")
    if owner in (None, ""):
        if principal is not None and principal.owner_id:
            owner = principal.owner_id
        else:
            raise ValidationError("body field 'owner' is required")
    if not isinstance(owner, str):
        raise ValidationError("owner must be a string")
    _require_owner_read(principal, owner)
    return owner


def _required_body(body: dict[str, Any], name: str) -> Any:
    if name not in body or body[name] in (None, ""):
        raise ValidationError(f"body field '{name}' is required")
    return body[name]


def _body_choice(body: dict[str, Any], name: str, default: str) -> str:
    value = body.get(name)
    if value in (None, ""):
        return default
    if not isinstance(value, str):
        raise ValidationError(f"body field '{name}' must be a string")
    return value


def _opt_str(body: dict[str, Any], name: str, default: str = "") -> str:
    value = body.get(name)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValidationError(f"body field '{name}' must be a string")
    return value or default


def _prepare_ingest(body: dict[str, Any], principal: Principal | None) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValidationError("each observation must be an object")
    owner = body.get("owner")
    author_kind = body.get("author_kind")
    model = body.get("model")
    if author_kind is not None and not isinstance(author_kind, str):
        raise ValidationError("body field 'author_kind' must be a string")
    if owner in (None, ""):
        if principal is not None and principal.owner_id:
            owner = principal.owner_id
        else:
            raise ValidationError("body field 'owner' is required")
    if principal is not None:
        if not principal.is_master and principal.owner_id != str(owner).strip().lower():
            raise ForbiddenError("This credential belongs to another owner")
        if principal.kind == "agent":
            if author_kind not in (None, "", "agent"):
                raise ForbiddenError("An agent credential cannot write the human lane")
            if model not in (None, "", principal.model):
                raise ForbiddenError("An agent credential cannot write another model's lane")
            author_kind = "agent"
            model = principal.model
        elif principal.kind == "human":
            if author_kind not in (None, "", "human"):
                raise ForbiddenError("A human credential cannot write an agent lane")
            if model not in (None, ""):
                raise ForbiddenError("A human credential cannot name a model")
            author_kind = "human"
            model = None
    if owner is None:
        raise ValidationError("body field 'owner' is required")
    return {
        "owner": owner,
        "text": _required_body(body, "text"),
        "author_kind": author_kind or "human",
        "author_name": _opt_str(body, "author_name", ""),
        "model": model,
        "role": _opt_str(body, "role", "user"),
        "source": _opt_str(body, "source", "chat"),
        "conversation_id": body.get("conversation_id"),
        "observed_at": body.get("observed_at"),
        "definitions": body.get("definitions"),
        "extract": bool(body.get("extract", False)),
        "provisional_terms": _validate_provisional_terms(body),
        "metadata": body.get("metadata"),
        "principal": principal,
    }


def _validate_provisional_terms(body: dict[str, Any]) -> bool | None:
    value = body.get("provisional_terms")
    if value is not None and not isinstance(value, bool):
        raise ValidationError("body field 'provisional_terms' must be a boolean or null")
    return value


def _prepare_define(body: dict[str, Any], principal: Principal | None) -> dict[str, Any]:
    owner = body.get("owner")
    if owner in (None, "") and principal is not None and principal.owner_id:
        owner = principal.owner_id
    if owner in (None, ""):
        raise ValidationError("body field 'owner' is required")
    scope = body.get("scope") or "human"
    model = body.get("model")
    if principal is not None and not principal.is_master:
        if principal.owner_id != str(owner).strip().lower():
            raise ForbiddenError("This credential belongs to another owner")
        if principal.kind == "agent":
            if body.get("scope") not in (None, "", "agent"):
                raise ForbiddenError("An agent credential cannot write the human lane")
            if model not in (None, "", principal.model):
                raise ForbiddenError("An agent credential cannot write another model's lane")
            scope = "agent"
            model = principal.model
        elif principal.kind == "human":
            if body.get("scope") not in (None, "", "human"):
                raise ForbiddenError("A human credential cannot write an agent lane")
            if model not in (None, ""):
                raise ForbiddenError("A human credential cannot name a model")
            scope = "human"
            model = None
    return {
        "owner": owner,
        "scope": scope,
        "model": model,
        "term": _required_body(body, "term"),
        "definition": _required_body(body, "definition"),
        "source": str(body.get("source") or ("agent" if scope == "agent" else "manual")),
        "confidence": body.get("confidence"),
        "observed_at": body.get("observed_at"),
        "note": body.get("note"),
        "mode": str(body.get("mode") or "auto"),
        "sense_id": body.get("sense_id"),
        "principal": principal,
    }
