from __future__ import annotations

import pytest

from atwintology.errors import ForbiddenError


def test_agent_cannot_forge_definition_and_observation_provenance(runtime):
    service = runtime.service
    identity = service.create_credential(
        "alice", kind="agent", model="atlas-4b", label="audit"
    )
    agent = service.authenticate(identity["token"])
    with pytest.raises(ForbiddenError):
        service.define(
            owner="alice",
            scope="agent",
            model="atlas-4b",
            term="scope",
            definition="the reach of one task",
            source="manual",
            principal=agent,
        )
    with pytest.raises(ForbiddenError):
        service.ingest(
            owner="alice",
            text="The scope means the reach of one task.",
            author_kind="agent",
            model="atlas-4b",
            definitions=[
                {
                    "term": "scope",
                    "definition": "the reach of one task",
                    "source": "manual",
                }
            ],
            principal=agent,
        )
    with pytest.raises(ForbiddenError):
        service.ingest(
            owner="alice",
            text="The scope means the reach of one task.",
            author_kind="agent",
            model="atlas-4b",
            source="manual",
            principal=agent,
        )
