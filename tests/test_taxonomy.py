"""The owner taxonomy, its assignments, and the grid's classification overlay."""

from __future__ import annotations

import pytest

from atwintology.errors import ConflictError, ForbiddenError, NotFoundError
from conftest import make_runtime
from test_api import request, serve


def _seed(runtime):
    runtime.service.define(owner="alice", term="dolphin", definition="an aquatic mammal")
    runtime.service.define(owner="alice", term="fish", definition="an aquatic animal")
    runtime.service.define(owner="alice", term="whale", definition="a large aquatic mammal")
    animal = runtime.taxonomy.create_class("alice", "Animal")
    mammal = runtime.taxonomy.create_class("alice", "Mammal", parent=animal["id"])
    fish = runtime.taxonomy.create_class("alice", "Fish", parent=animal["id"])
    return animal, mammal, fish


def test_classes_have_paths_and_assignments_reach_the_grid(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        animal, mammal, fish = _seed(runtime)
        dolphin = runtime.taxonomy.assign_term("alice", "dolphin", "Mammal")
        runtime.taxonomy.assign_term("alice", "fish", "Fish")
        runtime.taxonomy.assign_term("alice", "whale", "Mammal")
        feed = runtime.service.language_updates(
            owner="alice", client_id="taxonomy-test"
        )
        assert any(
            event["kind"] == "taxonomy.assigned"
            and event["payload"].get("class") == "Mammal"
            for event in feed["events"]
        )
        classes = runtime.taxonomy.list_classes("alice")["classes"]
        by_id = {item["id"]: item for item in classes}
        assert by_id[animal["id"]]["path"] == ["Animal"]
        assert by_id[mammal["id"]]["path"] == ["Animal", "Mammal"]
        assert by_id[fish["id"]]["path"] == ["Animal", "Fish"]
        assert dolphin["class"] == "Mammal"

        grid = runtime.retrieval.grid("alice")
        nodes = {node["term"]: node for node in grid["nodes"]}
        assert mammal["id"] in nodes["dolphin"]["class_ids"]
        assert mammal["id"] in nodes["whale"]["class_ids"]
        assert fish["id"] in nodes["fish"]["class_ids"]
        taxonomy = {item["id"]: item for item in grid["taxonomy"]}
        assert taxonomy[mammal["id"]]["path"] == ["Animal", "Mammal"]
        # Animal is an ancestor with no direct member and still belongs on the plate.
        assert animal["id"] in taxonomy
    finally:
        runtime.close()


def test_duplicate_classes_and_unknown_parents_are_refused(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        runtime.taxonomy.create_class("alice", "Animal")
        with pytest.raises(ConflictError):
            runtime.taxonomy.create_class("alice", "animal")
        with pytest.raises(NotFoundError):
            runtime.taxonomy.create_class("alice", "Mammal", parent="Missing")
    finally:
        runtime.close()


def test_an_agent_can_classify_its_own_lane_but_not_the_human_lane(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        runtime.taxonomy.create_class("alice", "Animal")
        identity = runtime.service.create_credential(
            "alice", kind="agent", model="atlas-4b", label="classifier"
        )
        principal = runtime.service.authenticate(identity["token"])
        agent_term = runtime.service.define(
            owner="alice",
            scope="agent",
            model="atlas-4b",
            term="dolphin",
            definition="an aquatic mammal",
            principal=principal,
        )
        runtime.service.define(
            owner="alice", term="human-dolphin", definition="the human word"
        )
        updates = runtime.service.language_updates(
            owner="alice", principal=principal
        )
        runtime.service.language_ack(
            owner="alice",
            cursor=updates["cursor"],
            principal=principal,
        )
        assigned = runtime.taxonomy.assign_term(
            "alice",
            "dolphin",
            "Animal",
            scope="agent",
            model="atlas-4b",
            principal=principal,
        )
        assert assigned["sense_id"] == agent_term["sense_id"]
        with pytest.raises(ForbiddenError):
            runtime.taxonomy.assign_term(
                "alice",
                "human-dolphin",
                "Animal",
                scope="human",
                principal=principal,
            )
    finally:
        runtime.close()


def test_taxonomy_api_creates_and_classifies_terms(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        runtime.service.define(owner="alice", term="dolphin", definition="an aquatic mammal")
        with serve(runtime) as port:
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/taxonomy/classes",
                body={"owner": "alice", "name": "Animal"},
            )
            assert status == 201, payload
            animal_id = payload["id"]
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/taxonomy/classes",
                body={"owner": "alice", "name": "Mammal", "parent": "Animal"},
            )
            assert status == 201, payload
            assert payload["path"] == ["Animal", "Mammal"]
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/taxonomy/assign",
                body={"owner": "alice", "term": "dolphin", "class": "Mammal"},
            )
            assert status == 200, payload
            assert payload["class"] == "Mammal"
            status, _, payload, _ = request(
                port, "GET", "/api/v1/taxonomy?owner=alice"
            )
            assert status == 200
            assert {item["name"] for item in payload["classes"]} == {"Animal", "Mammal"}
            assert animal_id in {item["id"] for item in payload["classes"]}
    finally:
        runtime.close()
