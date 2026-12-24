"""Coverage-guided Atheris harness for the HTTP API request parser surface.

Targets the real url/query split, the query helper functions, the path-id
helper, and ApiHandler._read_json with malformed paths, arbitrary control
characters, oversized values, and invalid JSON. The public error labels are
fixed; no request byte may be reflected into an error message.

Run on Linux (Atheris does not provide a Windows wheel):

    python fuzz/fuzz_api_parsing.py -max_total_time=60
"""

from __future__ import annotations

import io
import json
import sys
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlsplit

import atheris

with atheris.instrument_imports(include=["atwintology"]):
    from atwintology import api
    from atwintology.errors import AtwintologyError

# message -> (code, status). These are the only labels the helper surface may
# emit; the message text is a fixed constant, not a formatted request value.
_LABELS = {
    "query parameter 'owner' is required": ("invalid_request", 400),
    "query parameter 'limit' must be an integer": ("invalid_request", 400),
    "query parameter 'offset' must be an integer": ("invalid_request", 400),
    "Resource not found": ("not_found", 404),
    "Content-Type must be application/json": ("invalid_request", 400),
    "Content-Length is required": ("invalid_request", 400),
    "Content-Length is invalid": ("invalid_request", 400),
    "Multiple Content-Length values are not allowed": ("invalid_request", 400),
    "Request body is empty": ("invalid_request", 400),
    "Request body is too large": ("payload_too_large", 413),
    "Request body ended early": ("invalid_request", 400),
    "Request body is not valid UTF-8 JSON": ("invalid_request", 400),
    "The request body must be a JSON object": ("invalid_request", 400),
}


def _check_error(error: AtwintologyError) -> None:
    expected = _LABELS.get(error.message)
    if expected is None:
        raise AssertionError(f"unexpected parser error label: {error.message[:160]!r}")
    if (error.code, error.status) != expected:
        raise AssertionError(
            f"label {error.message!r} has code/status {error.code!r}/{error.status!r}"
        )


def _call(function, *args):
    """Call a helper, accepting only its fixed public error label."""
    try:
        return True, function(*args)
    except AtwintologyError as error:
        _check_error(error)
        return False, None


def _check_query(query: dict[str, list[str]]) -> None:
    ok, value = _call(api._required, query, "owner")
    if ok and (not isinstance(value, str) or not value):
        raise AssertionError("_required returned an invalid value")

    ok, value = _call(api._optional, query, "owner")
    if ok and value is not None and not isinstance(value, str):
        raise AssertionError("_optional returned an invalid value")

    ok, value = _call(api._int_query, query, "limit", 50)
    if ok and not isinstance(value, int):
        raise AssertionError("_int_query returned an invalid value")
    ok, value = _call(api._int_query, query, "offset", 0)
    if ok and not isinstance(value, int):
        raise AssertionError("_int_query returned an invalid value")

    ok, value = _call(api._scope, query)
    if ok and not isinstance(value, str):
        raise AssertionError("_scope returned an invalid value")
    ok, value = _call(api._model, query)
    if ok and value is not None and not isinstance(value, str):
        raise AssertionError("_model returned an invalid value")
    ok, value = _call(api._language_owner, query, None)
    if ok and not isinstance(value, str):
        raise AssertionError("_language_owner returned an invalid value")


def _fuzz_query(fdp: atheris.FuzzedDataProvider) -> None:
    raw_query = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 256))
    _check_query(parse_qs(raw_query, keep_blank_values=True))


def _fuzz_target(fdp: atheris.FuzzedDataProvider) -> None:
    raw = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 256))
    if fdp.ConsumeBool():
        raw = f"{api.API_PREFIX}/{raw.lstrip('/')}"
    if fdp.ConsumeBool():
        raw += "?" + fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 256))
    try:
        split = urlsplit(raw)
    except ValueError:
        # urlsplit rejects malformed authorities by contract; the HTTP handler
        # owns turning that refusal into a response.
        return
    path = unquote(split.path)
    _check_query(parse_qs(split.query, keep_blank_values=True))
    if path.startswith(f"{api.API_PREFIX}/clarifications/"):
        _check_path_id(path)


def _check_path_id(path: str) -> None:
    try:
        value = api._path_int(path)
    except AtwintologyError as error:
        _check_error(error)
        return
    if not isinstance(value, int):
        raise AssertionError("_path_int returned an invalid value")


def _fuzz_path_id(fdp: atheris.FuzzedDataProvider) -> None:
    kind = fdp.ConsumeIntInRange(0, 2)
    if kind == 0:
        tail = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 64))
    elif kind == 1:
        tail = "9" * fdp.ConsumeIntInRange(0, 5000)
    else:
        tail = str(fdp.ConsumeIntInRange(-1_000_000, 1_000_000))
    _check_path_id(f"{api.API_PREFIX}/clarifications/{tail}")


class _Headers:
    """The two header lookups ApiHandler uses, with the real case folding."""

    def __init__(self, content_type: str, content_length: str | None) -> None:
        self._values = {"content-type": content_type}
        if content_length is not None:
            self._values["content-length"] = content_length

    def get(self, name: str, default: str | None = None) -> str | None:
        return self._values.get(name.lower(), default)

    def get_all(self, name: str) -> list[str]:
        value = self._values.get(name.lower())
        return [] if value is None else [value]


class _Handler:
    """Just enough of ApiHandler for the body parser, using the real helpers."""

    def __init__(self, headers: _Headers, body: bytes, runtime) -> None:
        self.headers = headers
        self.rfile = io.BytesIO(body)
        self.close_connection = False
        self._body_consumed = False
        self._runtime_reference = runtime

    def _runtime(self):
        return self._runtime_reference

    def _content_length(self) -> int | None:
        return api.ApiHandler._content_length(self)


def _read_json(content_type: str, content_length: str | None, body: bytes, limit: int) -> None:
    headers = _Headers(content_type, content_length)
    runtime = SimpleNamespace(config=SimpleNamespace(max_body_bytes=limit))
    handler = _Handler(headers, body, runtime)
    try:
        payload = api.ApiHandler._read_json(handler)
    except AtwintologyError as error:
        _check_error(error)
        return
    if not isinstance(payload, dict):
        raise AssertionError("_read_json returned a non-object payload")


def _fuzz_json(fdp: atheris.FuzzedDataProvider) -> None:
    limit = fdp.ConsumeIntInRange(0, 4096)
    mode = fdp.ConsumeIntInRange(0, 4)
    content_type = "application/json"
    content_length: str | None
    body: bytes

    if mode == 0:
        content_type = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 64))
        content_length = "0"
        body = b""
    elif mode == 1:
        content_length = None
        body = b""
    elif mode == 2:
        if fdp.ConsumeBool():
            content_length = "9" * fdp.ConsumeIntInRange(1, 5000)
        else:
            content_length = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 64))
        body = fdp.ConsumeBytes(fdp.ConsumeIntInRange(0, 64))
    elif mode == 3:
        content_length = str(fdp.ConsumeIntInRange(-2, 64))
        body = fdp.ConsumeBytes(fdp.ConsumeIntInRange(0, 128))
    else:
        text = fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 64))
        if fdp.ConsumeBool():
            body = json.dumps(
                {
                    "owner": text,
                    "text": text,
                    "author_kind": fdp.ConsumeUnicodeNoSurrogates(8),
                    "values": [text, 1, 1.5, True, None],
                }
            ).encode("utf-8")
            if fdp.ConsumeBool() and body:
                body = body[: fdp.ConsumeIntInRange(0, len(body) - 1)]
        else:
            body = fdp.ConsumeBytes(fdp.ConsumeIntInRange(0, 256))
        content_length = str(len(body))

    _read_json(content_type, content_length, body, limit)


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    target = fdp.ConsumeIntInRange(0, 3)
    if target == 0:
        _fuzz_query(fdp)
    elif target == 1:
        _fuzz_target(fdp)
    elif target == 2:
        _fuzz_path_id(fdp)
    else:
        _fuzz_json(fdp)


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
