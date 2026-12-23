from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from atwintology.errors import ModelOutputError, ProviderUnavailable
from atwintology.providers import (
    _is_chat_model,
    _is_embedding_model,
    _model_size,
    _normalize,
    _read_json,
    parse_json_payload,
)


def test_normalization_rejects_large_finite_values(runtime):
    with np.errstate(over="ignore", invalid="ignore"):
        with pytest.raises(ProviderUnavailable):
            _normalize([1e40] * 8)


def test_parse_json_payload_normalises_deep_recursion(monkeypatch):
    def boom(self, *args, **kwargs):
        raise RecursionError("too deep")

    monkeypatch.setattr(json.JSONDecoder, "raw_decode", boom)
    with pytest.raises(ModelOutputError):
        parse_json_payload('{"term": "scope"}')


def test_ollama_tag_fields_are_validated():
    assert _is_embedding_model({"name": "m", "capabilities": 3}) is False
    assert _is_chat_model({"name": "m", "capabilities": 3}) is True
    assert _model_size({"size": "not-an-int"}) == 0


def test_model_gateway_does_not_follow_redirects():
    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/")
            self.end_headers()

        def log_message(self, format, *args):  # noqa: A003
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(Exception) as caught:
            _read_json(f"http://127.0.0.1:{server.server_address[1]}/")
        assert "endpoint failure" in str(caught.value).lower()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
