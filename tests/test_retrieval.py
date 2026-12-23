from __future__ import annotations

import time

import pytest

from atwintology.errors import NotFoundError, ValidationError


BASE = 1_800_000_000_000


def _seed(runtime):
    now = int(time.time() * 1000)
    service = runtime.service
    service.ingest(
        owner="alice",
        text="Use gabagoo to clear the backlog.",
        observed_at=now - 2 * 86_400_000,
        definitions=[{"term": "gabagoo", "definition": "spawn twenty agents"}],
    )
    service.ingest(
        owner="alice",
        text="A rigorous review before we ship.",
        observed_at=now - 1 * 86_400_000,
        definitions=[
            {"term": "rigorous", "definition": "thorough and verifiable"},
            {"term": "review", "definition": "a second set of eyes"},
        ],
    )
    for days_ago in (3, 2, 1):
        service.ingest(
            owner="alice",
            text="rigorous review",
            observed_at=now - days_ago * 3_600_000,
        )
    service.ingest(
        owner="alice",
        text="A rigorous trace for the agent.",
        author_kind="agent",
        model="atlas-4b",
        observed_at=now - 1_000,
        definitions=[{"term": "trace", "definition": "the recorded path of a run"}],
    )


def test_browse_and_pagination(fake_runtime):
    _seed(fake_runtime)
    first = fake_runtime.retrieval.browse("alice", scope="human", limit=2, offset=0)
    second = fake_runtime.retrieval.browse("alice", scope="human", limit=2, offset=2)
    assert first["total"] > 2
    assert len(first["items"]) == 2
    assert first["has_more"] is True
    assert {item["norm"] for item in first["items"]}.isdisjoint(
        {item["norm"] for item in second["items"]}
    )
    alpha = fake_runtime.retrieval.browse("alice", scope="human", sort="alpha", limit=50)
    assert [item["norm"] for item in alpha["items"]] == sorted(
        item["norm"] for item in alpha["items"]
    )
    with pytest.raises(ValidationError):
        fake_runtime.retrieval.browse("alice", sort="nope")


def test_search_combines_lexical_and_semantic_hits(fake_runtime):
    _seed(fake_runtime)
    lexical = fake_runtime.retrieval.search("alice", query="verifiable", limit=10)
    assert lexical["items"]
    assert lexical["items"][0]["norm"] == "rigorous"
    semantic = fake_runtime.retrieval.search("alice", query="robot", limit=10)
    assert semantic["items"]
    assert semantic["items"][0]["norm"] == "gabagoo"
    # FTS operators in user text must be treated as text, not query syntax.
    injected = fake_runtime.retrieval.search('alice', query='" OR 1=1 --', limit=10)
    assert isinstance(injected["items"], list)


def test_search_respects_view_and_owner(fake_runtime):
    _seed(fake_runtime)
    human = fake_runtime.retrieval.search("alice", query="trace", scope="human", limit=10)
    agent = fake_runtime.retrieval.search(
        "alice", query="trace", scope="agent", model="atlas-4b", limit=10
    )
    collated = fake_runtime.retrieval.search("alice", query="trace", scope="collated", limit=10)
    assert not any(item["norm"] == "trace" for item in human["items"])
    assert agent["items"] and agent["items"][0]["norm"] == "trace"
    assert collated["items"] and collated["items"][0]["norm"] == "trace"
    missing = fake_runtime.retrieval.browse("nobody", limit=10)
    assert missing["items"] == []
    assert missing["total"] == 0


def test_detail_returns_history_evidence_and_entropy(fake_runtime):
    _seed(fake_runtime)
    detail = fake_runtime.retrieval.detail("alice", term="rigorous")
    assert detail["term"]
    assert detail["senses"]
    assert detail["senses"][0]["revisions"]
    assert detail["timestamp_token"]["total"] >= 4
    assert detail["occurrences"]
    assert detail["occurrences"][0]["context"]
    assert detail["lexicons"]
    assert "ambiguity" in detail
    with pytest.raises(NotFoundError):
        fake_runtime.retrieval.detail("alice", term="not-a-word")


def test_detail_has_timeline_morphology_and_pragmatics(fake_runtime):
    _seed(fake_runtime)
    detail = fake_runtime.retrieval.detail("alice", term="rigorous")
    # A dense 30-day series, not just the compact timestamp token.
    assert len(detail["timeline"]) == 30
    assert sum(point["count"] for point in detail["timeline"]) == 4
    assert len(detail["activity"]["spark"]) == 30
    assert detail["stem"] == "rigorous"
    assert detail["variants"][0]["surface"] == "rigorous"
    pragmatics = detail["pragmatics"]
    assert pragmatics["roles"][0]["role"] == "user"
    assert pragmatics["roles"][0]["uses"] == 4
    assert pragmatics["sources"][0]["source"] == "chat"
    assert pragmatics["authors"][0]["author_kind"] == "human"
    assert pragmatics["authors"][0]["uses"] == 4


def test_grid_has_every_term_and_expands(fake_runtime):
    _seed(fake_runtime)
    grid = fake_runtime.retrieval.grid("alice")
    all_terms = fake_runtime.retrieval.browse("alice", limit=200)
    assert grid["count"] == all_terms["total"]
    assert grid["width"] * grid["height"] >= grid["count"]
    cells = {(node["column"], node["row"]) for node in grid["nodes"]}
    assert len(cells) == grid["count"]
    assert grid["projection"] == "pca2"
    empty = fake_runtime.retrieval.grid("nobody")
    assert empty["count"] == 0


def test_vector_index_refreshes_incrementally(fake_runtime):
    service = fake_runtime.service
    index = fake_runtime.retrieval.index
    service.define(owner="alice", term="alpha", definition="a first meaning")
    fake_runtime.retrieval.search("alice", query="first", limit=5)
    assert index._full_rebuilds == 1
    size = index._sense_ids.size
    service.ingest(owner="alice", text="alpha", observed_at=1_800_000_000_000)
    fake_runtime.retrieval.search("alice", query="first", limit=5)
    assert index._full_rebuilds == 1
    assert index._sense_ids.size == size
    service.define(owner="alice", term="beta", definition="a second meaning")
    fake_runtime.retrieval.search("alice", query="second", limit=5)
    assert index._sense_ids.size == size + 1
    assert index._full_rebuilds == 1
    service.define(
        owner="alice",
        term="alpha",
        definition="a revised first meaning",
        mode="update",
    )
    fake_runtime.retrieval.search("alice", query="revised", limit=5)
    assert index._sense_ids.size == size + 1
    assert index._full_rebuilds == 1


def test_overview_has_counts_and_recent_evidence(fake_runtime):
    _seed(fake_runtime)
    overview = fake_runtime.retrieval.overview("alice", scope="collated")
    assert overview["counts"]["terms"] >= 5
    assert overview["counts"]["observations"] >= 6
    assert overview["counts"]["uses"] >= 10
    assert overview["observations"]
    assert overview["trending"]
    assert overview["top"]
    assert overview["lexicons"]
