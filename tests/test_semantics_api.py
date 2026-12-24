from __future__ import annotations

from conftest import make_runtime
from test_api import request, serve
from test_approval import _add_conflict, _seed as _seed_approval, _sense_of_kind
from test_semantics import _seed as _seed_semantics


def _content_type(headers: dict[str, str]) -> str:
    for key, value in headers.items():
        if key.lower() == "content-type":
            return value
    return ""


def test_ontology_routes_describe_validate_export_and_mapping(runtime):
    _seed_semantics(runtime)
    with serve(runtime) as port:
        status, _, payload, _ = request(
            port, "GET", "/api/v1/ontology?owner=alice"
        )
        assert status == 200
        assert payload["vocabulary"].startswith("https://atwintology.example/ns#")
        assert any(item["label"] == "Sense" for item in payload["classes"])
        assert payload["rules"]

        status, _, payload, _ = request(
            port, "GET", "/api/v1/ontology/validate?owner=alice"
        )
        assert status == 200
        assert payload["conforms"] is True
        assert payload["owl"]["consistent"] is True

        status, headers, payload, raw = request(
            port,
            "GET",
            "/api/v1/ontology/export?owner=alice&format=turtle",
        )
        assert status == 200
        assert payload is None
        assert "text/turtle" in _content_type(headers)
        assert b"atw:Sense" in raw

        status, headers, _, raw = request(
            port, "GET", "/api/v1/ontology/mappings?owner=alice"
        )
        assert status == 200
        assert "text/turtle" in _content_type(headers)
        assert b"rr:TriplesMap" in raw

        status, _, payload, _ = request(
            port, "GET", "/api/v1/ontology/export?owner=alice&format=nope"
        )
        assert status == 400
        assert payload["error"]["code"] == "invalid_request"


def test_sparql_route_is_bounded_and_owner_scoped(runtime):
    _seed_semantics(runtime)
    with serve(runtime) as port:
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ontology/sparql",
            body={
                "owner": "alice",
                "query": "SELECT ?sense WHERE { ?sense a atw:Sense } ORDER BY ?sense",
                "limit": 10,
            },
        )
        assert status == 200
        assert payload["row_count"] == 2
        assert payload["truncated"] is False

        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ontology/sparql",
            body={
                "owner": "alice",
                "query": "SELECT * WHERE { ?s atw:supersedes+ ?o }",
            },
        )
        assert status == 400
        assert payload["error"]["code"] == "invalid_request"
        assert "Unbounded" in payload["error"]["message"]

        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/ontology/sparql",
            body={"owner": "alice", "query": "ASK { ?s ?p ?o }", "limit": 0},
        )
        assert status == 400
        assert payload["error"]["code"] == "invalid_request"


def test_approval_route_requires_a_human_or_owner_credential(tmp_path):
    runtime = make_runtime(tmp_path, token="master-secret")
    try:
        _seed_approval(runtime)
        agent_sense = _sense_of_kind(runtime.service, "agent")
        created = runtime.service.create_credential(
            "alice", kind="agent", model="atlas", label="api approval test"
        )
        agent = {"Authorization": f"Bearer {created['token']}"}
        master = {"Authorization": "Bearer master-secret"}
        with serve(runtime) as port:
            status, _, payload, _ = request(
                port, "GET", "/api/v1/ontology?owner=alice"
            )
            assert status == 401
            status, _, payload, _ = request(
                port, "GET", "/api/v1/ontology?owner=alice", headers=agent
            )
            assert status == 200

            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/approve",
                body={"owner": "alice", "sense_id": agent_sense},
                headers=agent,
            )
            assert status == 403
            assert payload["error"]["code"] == "forbidden"

            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/approve",
                body={"owner": "alice", "sense_id": agent_sense},
                headers=master,
            )
            assert status == 200
            assert payload["approved"] is True

            status, _, payload, _ = request(
                port,
                "GET",
                "/api/v1/approvals?owner=alice",
                headers=agent,
            )
            assert status == 200
            assert any(
                row["decision"] == "approve" and row["sense_id"] == agent_sense
                for row in payload["approvals"]
            )

            bob = runtime.service.create_credential(
                "bob", kind="agent", model="atlas", label="bob agent"
            )
            bob_headers = {"Authorization": f"Bearer {bob['token']}"}
            status, _, payload, _ = request(
                port, "GET", "/api/v1/ontology?owner=alice", headers=bob_headers
            )
            assert status == 403
    finally:
        runtime.close()


def test_approval_route_returns_the_validation_report_on_refusal(runtime):
    human, agent = _seed_approval(runtime)
    _add_conflict(runtime.service, human["sense_id"], agent["sense_id"])
    with serve(runtime) as port:
        status, _, payload, _ = request(
            port,
            "POST",
            "/api/v1/approve",
            body={"owner": "alice", "sense_id": agent["sense_id"]},
        )
        assert status == 422
        assert payload["error"]["code"] == "validation_failed"
        report = payload["error"]["validation"]
        assert report["conforms"] is False
        assert report["shacl_conforms"] is False
        assert any(
            "never both equivalent and contrasting" in (result["message"] or "")
            for result in report["results"]
        )
