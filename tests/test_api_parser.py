from __future__ import annotations

import socket

import pytest

from atwintology.api import _path_int
from atwintology.errors import NotFoundError
from test_api import request, serve


def test_path_int_refuses_non_ascii_and_over_limit_digits():
    for tail in ("\u00b2", "9" * 5000):
        with pytest.raises(NotFoundError):
            _path_int(f"/api/v1/clarifications/{tail}")


def test_invalid_path_int_stays_a_404_not_a_500(runtime):
    with serve(runtime) as port:
        status, _, payload, _ = request(
            port, "GET", "/api/v1/clarifications/%C2%B2"
        )
        assert status == 404, payload


def test_unparseable_request_target_does_not_escape_the_handler(runtime):
    with serve(runtime) as port:
        status, _, payload, _ = request(port, "GET", "//[")
        assert status in {400, 404}, (status, payload)


def _raw_exchange(port, payload: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        client.settimeout(5)
        client.sendall(payload)
        chunks = []
        while True:
            chunk = client.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks)


def test_get_with_body_closes_instead_of_parsing_a_second_request(runtime):
    with serve(runtime) as port:
        host = f"127.0.0.1:{port}"
        smuggled = (
            b"GET /api/v1/health HTTP/1.1\r\n"
            b"Host: " + host.encode() + b"\r\n"
            b"Connection: close\r\n\r\n"
        )
        outer = (
            b"GET /api/v1/health HTTP/1.1\r\n"
            b"Host: " + host.encode() + b"\r\n"
            b"Content-Length: " + str(len(smuggled)).encode() + b"\r\n"
            b"Connection: keep-alive\r\n\r\n" + smuggled
        )
        response = _raw_exchange(port, outer)
        assert response.startswith(b"HTTP/1.1 200 ")
        assert response.count(b"HTTP/1.1 ") == 1


def test_duplicate_content_length_is_rejected(runtime):
    with serve(runtime) as port:
        host = f"127.0.0.1:{port}"
        body = b'{"owner":"alice","text":"must-not-land"}'
        outer = (
            b"POST /api/v1/ingest HTTP/1.1\r\n"
            b"Host: " + host.encode() + b"\r\n"
            b"Origin: http://" + host.encode() + b"\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\n"
            b"Connection: keep-alive\r\n\r\n" + body
        )
        response = _raw_exchange(port, outer)
        assert response.startswith(b"HTTP/1.1 400 ")
        assert b"HTTP/1.1 201" not in response
    assert "alice" not in {owner["id"] for owner in runtime.service.list_owners()}


def test_absolute_form_invalid_target_is_a_client_error_not_a_500(runtime):
    with serve(runtime) as port:
        host = f"127.0.0.1:{port}"
        outer = (
            b"GET http://[ HTTP/1.1\r\n"
            b"Host: " + host.encode() + b"\r\n"
            b"Connection: close\r\n\r\n"
        )
        response = _raw_exchange(port, outer)
        assert b"HTTP/1.1 500" not in response
        assert response.startswith(b"HTTP/1.1 4")
