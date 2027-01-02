from __future__ import annotations

import http.client
import json
import socket
import threading
from contextlib import contextmanager


from atwintology.api import ApiServer, _same_host
from atwintology.worker import LexiconWorker
from conftest import FakeChat, FakeEmbedder, make_runtime


@contextmanager
def serve(runtime):
    server = ApiServer(runtime, ("127.0.0.1", 0))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def request(port, method, path, *, body=None, headers=None, raw=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hdrs = dict(headers or {})
    if raw is not None:
        data = raw
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    else:
        data = None
    connection.request(method, path, body=data, headers=hdrs)
    response = connection.getresponse()
    payload = response.read()
    connection.close()
    parsed = None
    if payload:
        try:
            parsed = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = None
    return response.status, dict(response.getheaders()), parsed, payload


def test_lead_route_and_current_mode_agent_clarification(fake_runtime):
    with serve(fake_runtime) as port:
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/lead",
            body={"owner": "alice", "model": "architect"},
        )
        assert status == 200
        assert payload["lead_model"] == "architect"
        status, _, payload, _ = request(
            port, "GET", "/api/v1/lead?owner=alice"
        )
        assert status == 200
        assert payload["lead_model"] == "architect"

        status, _, _, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body={
                "owner": "alice",
                "text": "Roaming and wandering are both walking around.",
                "definitions": [
                    {"term": "roaming", "definition": "walking around without a route"},
                    {
                        "term": "wandering",
                        "definition": "walking around without a route or aim",
                    },
                ],
            },
        )
        assert status == 201
        status, _, payload, _ = request(
            port, "GET", "/api/v1/clarifications?owner=alice"
        )
        assert status == 200
        item = payload["clarifications"][0]
        assert item["similarity"] >= fake_runtime.config.clarify_agent_min

        identity = fake_runtime.service.create_credential(
            "alice", kind="agent", model="atlas-a", label="API"
        )
        headers = {
            "Authorization": f"Bearer {identity['token']}",
            "X-Atwin-Agent-Id": "api-client",
        }
        status, _, payload, _ = request(
            port,
            "GET",
            "/api/v1/language/updates?owner=alice&client=api-client",
            headers=headers,
        )
        assert status == 200
        status, _, _, _ = request(
            port,
            "POST",
            "/api/v1/language/ack",
            headers=headers,
            body={"owner": "alice", "client_id": "api-client", "cursor": payload["cursor"]},
        )
        assert status == 200
        status, _, payload, _ = request(
            port,
            "POST",
            f"/api/v1/clarifications/{item['id']}",
            headers=headers,
            body={"resolution": "same", "note": "same by high similarity"},
        )
        assert status == 200
        assert payload["status"] == "resolved"


def test_health_static_and_basic_flow(fake_runtime):
    with serve(fake_runtime) as port:
        status, headers, payload, _ = request(port, "GET", "/")
        assert status == 200
        assert "Content-Security-Policy" in headers
        status, _, payload, _ = request(port, "GET", "/api/v1/health")
        assert status == 200
        assert payload["auth_required"] is False

        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body={
                "owner": "alice",
                "text": "The rigorous review is useful.",
                "definitions": [
                    {"term": "rigorous", "definition": "thorough"},
                    {"term": "review", "definition": "a second set of eyes"},
                ],
                "observed_at": "2027-01-15T08:00:00Z",
            },
        )
        assert status == 201, payload
        assert payload["observation_id"] == 1

        status, _, payload, _ = request(
            port,
            "GET",
            "/api/v1/term?owner=alice&scope=human&term=rigorous",
        )
        assert status == 200
        assert payload["term"]
        assert payload["senses"][0]["definition"] == "thorough"

        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/define",
            body={
                "owner": "alice",
                "term": "rigorous",
                "definition": "thorough and verifiable",
                "mode": "update",
            },
        )
        assert status == 201
        assert payload["changed"] is True

        status, _, payload, _ = request(
            port, "GET", "/api/v1/terms?owner=alice&scope=human&q=verifiable"
        )
        assert status == 200
        assert payload["items"]
        assert payload["items"][0]["norm"] == "rigorous"

        status, _, payload, _ = request(
            port, "GET", "/api/v1/overview?owner=alice&scope=human"
        )
        assert status == 200
        assert payload["counts"]["terms"] >= 3
        assert payload["observations"]

        status, _, payload, _ = request(
            port, "GET", "/api/v1/grid?owner=alice&scope=human"
        )
        assert status == 200
        assert payload["count"] >= 3


def test_async_ingest_queue_and_idempotency(fake_runtime):
    with serve(fake_runtime) as port:
        body = {
            "owner": "alice",
            "text": "The rigorous review is useful.",
            "async": True,
            "definitions": [{"term": "rigorous", "definition": "thorough"}],
        }
        status, _, payload, _ = request(
            port, "POST", "/api/v1/ingest", body=body, headers={"Idempotency-Key": "turn-1"}
        )
        assert status == 202, payload
        first = payload["queued"]
        assert first["status"] == "pending"
        status, _, payload, _ = request(port, "GET", f"/api/v1/queue/{first['id']}")
        assert status == 200
        assert payload["status"] == "pending"
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body=body,
            headers={"Idempotency-Key": "turn-1"},
        )
        assert status == 202
        assert payload["queued"]["id"] == first["id"]
        assert payload["queued"]["deduplicated"] is True
        status, _, payload, _ = request(port, "GET", "/api/v1/queue?owner=alice")
        assert status == 200
        assert payload["counts"]["pending"] == 1

        batch = {
            "async": True,
            "observations": [
                {"owner": "alice", "text": "The backlog is growing."},
                {"owner": "alice", "text": "The trace is short."},
            ],
        }
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body=batch,
            headers={"Idempotency-Key": "batch-1"},
        )
        assert status == 202
        assert [item["ok"] for item in payload["results"]] == [True, True]
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body=batch,
            headers={"Idempotency-Key": "batch-1"},
        )
        assert status == 202
        status, _, payload, _ = request(port, "GET", "/api/v1/queue?owner=alice")
        assert payload["counts"]["pending"] == 3

        worker = LexiconWorker(fake_runtime.service)
        summary = worker.run_once()
        assert summary["done"] == 3
        status, _, payload, _ = request(port, "GET", "/api/v1/queue?owner=alice")
        assert payload["counts"]["done"] == 3
        status, _, payload, _ = request(port, "GET", f"/api/v1/queue/{first['id']}")
        assert status == 200
        assert payload["status"] == "done"
        assert payload["attempts"] == 1
        status, _, payload, _ = request(port, "GET", "/api/v1/status")
        assert payload["queue"]["counts"]["done"] == 3
        status, _, payload, _ = request(
            port, "GET", "/api/v1/term?owner=alice&scope=human&term=rigorous"
        )
        assert payload["senses"][0]["definition"] == "thorough"


def test_batch_reports_per_item_errors(fake_runtime):
    with serve(fake_runtime) as port:
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body={
                "observations": [
                    {"owner": "alice", "text": "first message"},
                    {"owner": "Bad Owner", "text": "broken"},
                    {"owner": "alice", "text": "second message"},
                ]
            },
        )
        assert status == 200
        assert len(payload["results"]) == 3
        assert [item["ok"] for item in payload["results"]] == [True, False, True]
        assert payload["results"][1]["error"]["code"] == "invalid_request"


def test_same_host_requires_the_default_port_and_scheme():
    assert _same_host("http://127.0.0.1:8755", "127.0.0.1:8755")
    assert not _same_host("http://127.0.0.1", "127.0.0.1:8755")
    assert not _same_host("http://127.0.0.1:80", "127.0.0.1:8755")
    assert not _same_host("https://127.0.0.1:8755", "127.0.0.1:8755")


def test_early_origin_rejection_closes_the_socket_without_parsing_the_body(fake_runtime):
    with serve(fake_runtime) as port:
        host = f"127.0.0.1:{port}"
        inner_body = b'{"owner":"alice","text":"must-not-land"}'
        smuggled = (
            b"POST /api/v1/ingest HTTP/1.1\r\n"
            b"Host: " + host.encode() + b"\r\n"
            b"Origin: http://" + host.encode() + b"\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(inner_body)).encode() + b"\r\n"
            b"Connection: close\r\n\r\n" + inner_body
        )
        outer = (
            b"POST /api/v1/ingest HTTP/1.1\r\n"
            b"Host: " + host.encode() + b"\r\n"
            b"Origin: https://evil.example\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(smuggled)).encode() + b"\r\n"
            b"Connection: keep-alive\r\n\r\n" + smuggled
        )
        with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
            client.sendall(outer)
            chunks = []
            while True:
                chunk = client.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        response = b"".join(chunks)
        head, _, _ = response.partition(b"\r\n\r\n")
        assert head.startswith(b"HTTP/1.1 403 ")
        assert b"HTTP/1.1 201" not in response
        assert b"must-not-land" not in response


def test_options_requires_an_allowed_host(fake_runtime):
    with serve(fake_runtime) as port:
        status, _, _, _ = request(
            port, "OPTIONS", "/api/v1/ingest", headers={"Host": "evil.example"}
        )
        assert status == 403


def test_successful_options_with_body_closes_before_parsing_the_next_request(fake_runtime):
    with serve(fake_runtime) as port:
        host = f"127.0.0.1:{port}"
        inner_body = b'{"owner":"alice","text":"must-not-land"}'
        smuggled = (
            b"POST /api/v1/ingest HTTP/1.1\r\n"
            b"Host: " + host.encode() + b"\r\n"
            b"Origin: http://" + host.encode() + b"\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(inner_body)).encode() + b"\r\n"
            b"Connection: close\r\n\r\n" + inner_body
        )
        outer = (
            b"OPTIONS /api/v1/ingest HTTP/1.1\r\n"
            b"Host: " + host.encode() + b"\r\n"
            b"Origin: http://" + host.encode() + b"\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(smuggled)).encode() + b"\r\n"
            b"Connection: keep-alive\r\n\r\n" + smuggled
        )
        with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
            client.sendall(outer)
            chunks = []
            while True:
                chunk = client.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        response = b"".join(chunks)
        head, _, body = response.partition(b"\r\n\r\n")
        assert head.startswith(b"HTTP/1.1 204 ")
        assert body == b""
        assert b"HTTP/1.1 201" not in response
        assert b"must-not-land" not in response
    owners = fake_runtime.service.list_owners()
    assert "alice" not in {owner["id"] for owner in owners}


def test_csrf_host_and_content_guards(fake_runtime):
    with serve(fake_runtime) as port:
        same = f"http://127.0.0.1:{port}"
        status, _, _, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body={"owner": "alice", "text": "nope"},
            headers={"Origin": "https://evil.example"},
        )
        assert status == 403
        status, _, _, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body={"owner": "alice", "text": "allowed"},
            headers={"Origin": same},
        )
        assert status == 201
        status, _, _, _ = request(
            port,
            "GET",
            "/api/v1/status",
            headers={"Host": "evil.example"},
        )
        assert status == 403
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            raw=b'{"owner":"alice","text":"x"}',
            headers={"Content-Type": "text/plain"},
        )
        assert status == 400
        assert payload["error"]["code"] == "invalid_request"
        status, _, payload, _ = request(
            port, "POST", "/api/v1/ingest", raw=b"not-json",
            headers={"Content-Type": "application/json"},
        )
        assert status == 400
        status, _, _, _ = request(port, "GET", "/api/v1/nope")
        assert status == 404
        status, _, _, _ = request(port, "GET", "/../etc/passwd")
        assert status == 404


def test_body_limit_returns_413(tmp_path):
    runtime = make_runtime(tmp_path, max_body=16_384, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        with serve(runtime) as port:
            big = json.dumps({"owner": "alice", "text": "x" * 20_000})
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                raw=big.encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            assert status == 413
            assert payload["error"]["code"] == "payload_too_large"
    finally:
        runtime.close()


def test_authenticated_mode_scopes_agents_and_master(tmp_path):
    runtime = make_runtime(
        tmp_path,
        token="master-secret",
        embedder=FakeEmbedder(),
        chat=FakeChat(),
    )
    try:
        runtime.service.create_owner("alice")
        runtime.service.create_owner("bob")
        identity = runtime.service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="test"
        )
        agent_token = identity["token"]
        master = {"Authorization": "Bearer master-secret"}
        agent = {"Authorization": f"Bearer {agent_token}"}
        with serve(runtime) as port:
            status, _, payload, _ = request(port, "GET", "/api/v1/health")
            assert status == 200
            assert payload["auth_required"] is True
            status, _, _, _ = request(port, "GET", "/api/v1/owners")
            assert status == 401
            status, _, _, _ = request(port, "GET", "/api/v1/owners", headers=master)
            assert status == 200
            status, _, payload, _ = request(port, "GET", "/api/v1/owners", headers=agent)
            assert status == 200
            assert [item["id"] for item in payload["owners"]] == ["alice"]

            status, _, _, _ = request(
                port, "GET", "/api/v1/overview?owner=bob", headers=agent
            )
            assert status == 403
            status, _, payload, _ = request(port, "GET", "/api/v1/status", headers=agent)
            assert status == 200
            assert payload["scope"] == "owner"
            assert "config" not in payload
            status, _, payload, _ = request(port, "GET", "/api/v1/me", headers=agent)
            assert status == 200
            assert payload["kind"] == "agent"
            assert payload["owner_id"] == "alice"
            status, _, payload, _ = request(
                port, "GET", "/api/v1/credentials?owner=alice", headers=agent
            )
            assert status == 200
            assert [item["id"] for item in payload["credentials"]] == [identity["id"]]

            status, _, _, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                body={"owner": "alice", "text": "human spoof", "author_kind": "human"},
                headers=agent,
            )
            assert status == 403
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                body={"text": "The agent observes the world."},
                headers=agent,
            )
            assert status == 201
            assert payload["lexicon_id"] == "agent:alice:atlas-4b"
            status, _, _, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                body={"text": "wrong lane", "model": "other-model"},
                headers=agent,
            )
            assert status == 403
            status, _, payload, _ = request(
                port,
                "GET",
                f"/api/v1/language/updates?owner=alice&client={identity['id']}",
                headers=agent,
            )
            assert status == 200
            status, _, _, _ = request(
                port,
                "POST",
                "/api/v1/language/ack",
                body={"owner": "alice", "cursor": payload["latest_cursor"]},
                headers=agent,
            )
            assert status == 200
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/define",
                body={"term": "rigorous", "definition": "thorough", "scope": "agent"},
                headers=agent,
            )
            assert status == 201
            status, _, _, _ = request(
                port,
                "POST",
                "/api/v1/define",
                body={"term": "rigorous", "definition": "human", "scope": "human"},
                headers=agent,
            )
            assert status == 403
            status, _, _, _ = request(
                port, "POST", "/api/v1/credentials", body={"owner": "alice"}, headers=agent
            )
            assert status == 403
            status, _, _, _ = request(
                port,
                "POST",
                "/api/v1/translate",
                body={
                    "text": "rigorous",
                    "source_owner": "alice",
                    "target_owner": "bob",
                },
                headers=agent,
            )
            assert status == 403

            status, _, credential_payload, _ = request(
                port,
                "POST",
                "/api/v1/credentials",
                body={"owner": "alice", "kind": "agent", "model": "other-model"},
                headers=master,
            )
            assert status == 201
            token = credential_payload["token"]
            second = {"Authorization": f"Bearer {token}"}
            status, _, payload, _ = request(port, "GET", "/api/v1/me", headers=second)
            assert status == 200
            assert payload["model"] == "other-model"
            status, _, _, _ = request(
                port,
                "DELETE",
                f"/api/v1/credentials/{credential_payload['id']}",
                headers=master,
            )
            assert status == 200
            status, _, _, _ = request(port, "GET", "/api/v1/me", headers=second)
            assert status == 401
            status, _, _, _ = request(port, "GET", "/api/v1/me", headers=agent)
            assert status == 200
            status, _, _, _ = request(port, "GET", "/api/v1/me", headers={"Authorization": "Bearer nope"})
            assert status == 401
    finally:
        runtime.close()


def test_agent_language_mesh_gate_ack_and_acts(tmp_path):
    runtime = make_runtime(
        tmp_path, token="master-secret", embedder=FakeEmbedder(), chat=FakeChat()
    )
    try:
        runtime.service.create_owner("alice")
        identity = runtime.service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="mesh-agent"
        )
        runtime.service.define(
            owner="alice", term="shared", definition="a shared word"
        )
        master = {"Authorization": "Bearer master-secret"}
        agent = {
            "Authorization": f"Bearer {identity['token']}",
            "X-Atwin-Agent-Id": "a-1",
        }
        with serve(runtime) as port:
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                body={"text": "The agent is behind the feed."},
                headers=agent,
            )
            assert status == 409
            assert payload["error"]["code"] == "language_sync_required"
            assert payload["error"]["cursor"] == 0
            assert payload["error"]["latest_cursor"] > 0

            status, _, payload, _ = request(
                port,
                "GET",
                "/api/v1/language/updates?owner=alice&client=a-1",
                headers=agent,
            )
            assert status == 200
            assert payload["since"] == 0
            assert any(event["kind"] == "sense.created" for event in payload["events"])
            cursor = payload["latest_cursor"]
            status, _, paid, _ = request(
                port,
                "POST",
                "/api/v1/language/ack",
                body={"owner": "alice", "client_id": "a-1", "cursor": cursor},
                headers=agent,
            )
            assert status == 200
            assert paid["cursor"] == cursor

            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                body={"text": "The agent has read the shared language."},
                headers=agent,
            )
            assert status == 201

            status, _, act, _ = request(
                port,
                "POST",
                "/api/v1/language/act",
                body={
                    "owner": "alice",
                    "term": "shared",
                    "act": "challenge",
                    "text": "Which shared meaning?",
                    "to": {"model": "atlas-4b"},
                    "request_id": "mesh-act-1",
                },
                headers=agent,
            )
            assert status == 201
            assert act["id"].startswith("lact_")
            assert act["deduplicated"] is False
            status, _, again, _ = request(
                port,
                "POST",
                "/api/v1/language/act",
                body={
                    "owner": "alice",
                    "term": "shared",
                    "act": "confirm",
                    "request_id": "mesh-act-1",
                },
                headers=agent,
            )
            assert status == 201
            assert again["id"] == act["id"]
            assert again["deduplicated"] is True

            status, _, agents, _ = request(
                port,
                "GET",
                "/api/v1/language/agents?owner=alice",
                headers=master,
            )
            assert status == 200
            assert any(row["client_id"] == "a-1" for row in agents["agents"])
            assert agents["latest_cursor"] >= act["event_seq"]
            status, _, status_payload, _ = request(
                port, "GET", "/api/v1/status", headers=agent
            )
            assert status == 200
            assert status_payload["language"]["latest_cursor"] >= act["event_seq"]
            assert "language_events" in status_payload["counts"]
    finally:
        runtime.close()


def test_translate_busy_returns_typed_503(fake_runtime):
    server = ApiServer(fake_runtime, ("127.0.0.1", 0))
    permits = 0
    try:
        for _ in range(4):
            assert server.translate_semaphore.acquire(blocking=False)
            permits += 1
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, _, payload, _ = request(
                server.server_address[1],
                "POST",
                "/api/v1/translate",
                body={
                    "text": "anything",
                    "source_owner": "alice",
                    "target_owner": "bob",
                },
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
        assert status == 503
        assert payload["error"]["code"] == "busy"
    finally:
        for _ in range(permits):
            server.translate_semaphore.release()


def test_master_can_cross_owner_translate(tmp_path):
    runtime = make_runtime(tmp_path, token="master-secret", embedder=FakeEmbedder(), chat=FakeChat())
    try:
        runtime.service.define(owner="alice", term="gabagoo", definition="spawn twenty agents")
        runtime.service.define(owner="bob", term="blorp", definition="spawn twenty agents")
        master = {"Authorization": "Bearer master-secret"}
        with serve(runtime) as port:
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/translate",
                body={
                    "text": "gabagoo",
                    "source_owner": "alice",
                    "target_owner": "bob",
                },
                headers=master,
            )
            assert status == 200
            assert payload["output"] == "blorp"
    finally:
        runtime.close()


def test_ingest_provisional_terms_must_be_boolean(fake_runtime):
    with serve(fake_runtime) as port:
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ingest",
            body={
                "owner": "alice",
                "text": "The quasar is bright.",
                "provisional_terms": "false",
            },
        )
        assert status == 400
        assert "provisional_terms" in (payload.get("error", {}).get("message") or "")

        for value in (None, True, False):
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                body={
                    "owner": "alice",
                    "text": f"The quasar {value} is bright.",
                    "provisional_terms": value,
                },
            )
            assert status == 201, payload
