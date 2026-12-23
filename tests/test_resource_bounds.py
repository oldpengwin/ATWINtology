"""Resource-exhaustion boundaries: payload size, page size, and page depth."""

from __future__ import annotations

import json

import pytest

from atwintology.errors import ValidationError
from atwintology.retrieval import CANDIDATE_LIMIT
from conftest import FakeChat, FakeEmbedder, make_runtime
from test_api import request, serve


class CountingEmbedder(FakeEmbedder):
    def __init__(self, dim: int = 6) -> None:
        super().__init__(dim)
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        return super().embed(texts)


def test_api_refuses_an_oversized_ingest_at_the_exact_body_boundary(tmp_path):
    limit = 16_384
    runtime = make_runtime(
        tmp_path, max_body=limit, embedder=FakeEmbedder(), chat=FakeChat()
    )
    try:
        with serve(runtime) as port:
            accepted_base = json.dumps(
                {"owner": "alice", "text": "fits exactly"}
            ).encode("utf-8")
            accepted = accepted_base + b" " * (limit - len(accepted_base))
            assert len(accepted) == limit
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                raw=accepted,
                headers={"Content-Type": "application/json"},
            )
            assert status == 201, payload

            rejected_base = json.dumps(
                {"owner": "alice", "text": "must not land"}
            ).encode("utf-8")
            rejected = rejected_base + b" " * (limit + 1 - len(rejected_base))
            assert len(rejected) == limit + 1
            status, _, payload, _ = request(
                port,
                "POST",
                "/api/v1/ingest",
                raw=rejected,
                headers={"Content-Type": "application/json"},
            )
            assert status == 413, payload
            assert payload["error"]["code"] == "payload_too_large"

            status, _, payload, _ = request(port, "GET", "/api/v1/status")
            assert status == 200
            assert payload["counts"]["observations"] == 1
    finally:
        runtime.close()


def test_ingest_and_enqueue_refuse_text_past_the_character_limit(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        limit = service.config.max_text_chars
        service.ingest(owner="alice", text="x" * limit)
        with pytest.raises(ValidationError, match="longer than"):
            service.ingest(owner="alice", text="x" * (limit + 1))
        with pytest.raises(ValidationError, match="longer than"):
            service.enqueue_ingest(owner="alice", text="x" * (limit + 1))
        assert service.status()["counts"]["observations"] == 1
        assert service.queue_status()["counts"]["pending"] == 0
    finally:
        runtime.close()


def test_invalid_page_bounds_are_refused_before_embedding_or_searching(
    tmp_path, monkeypatch
):
    embedder = CountingEmbedder()
    runtime = make_runtime(tmp_path, embedder=embedder, chat=FakeChat())
    try:
        service = runtime.service
        for index in range(3):
            service.define(
                owner="alice", term=f"term{index}", definition="a bounded meaning"
            )
        embedder.calls = 0
        search_calls = {"n": 0}
        original_index_search = runtime.retrieval.index.search

        def counting_index_search(*args, **kwargs):
            search_calls["n"] += 1
            return original_index_search(*args, **kwargs)

        monkeypatch.setattr(
            runtime.retrieval.index, "search", counting_index_search
        )
        bad_pages = (
            {"limit": 0},
            {"limit": -1},
            {"limit": 201},
            {"limit": 10**9},
            {"limit": "many"},
            {"offset": -1},
            {"offset": 100_001},
            {"offset": 10**9},
            {"offset": "deep"},
        )
        for page in bad_pages:
            with pytest.raises(ValidationError):
                runtime.retrieval.browse("alice", query="term", **page)
            with pytest.raises(ValidationError):
                runtime.retrieval.search("alice", query="term", **page)
        assert embedder.calls == 0
        assert search_calls["n"] == 0

        # The documented edges are accepted, and an offset of 100_000 still
        # spends only the capped candidate pool rather than offset * limit.
        result = runtime.retrieval.search(
            "alice", query="term", limit=200, offset=100_000
        )
        assert result["items"] == []
        assert result["limit"] == 200
        assert result["offset"] == 100_000
        assert search_calls["n"] == 1
    finally:
        runtime.close()


def test_candidate_pool_is_capped_for_a_deep_page(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        service.define(owner="alice", term="lantern", definition="a light in a case")
        observed = {}
        original_index_search = runtime.retrieval.index.search

        def capture_limit(query_vector, lexicon_ids, weights, *, limit=200, min_score=None):
            observed["limit"] = limit
            return original_index_search(
                query_vector,
                lexicon_ids,
                weights,
                limit=limit,
                min_score=min_score,
            )

        monkeypatch.setattr(runtime.retrieval.index, "search", capture_limit)
        runtime.retrieval.search("alice", query="lantern", limit=200, offset=100_000)
        assert observed == {"limit": CANDIDATE_LIMIT}
    finally:
        runtime.close()


def test_api_page_errors_are_400_and_not_server_failures(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        for index in range(3):
            service.define(
                owner="alice", term=f"term{index}", definition="a bounded meaning"
            )
        with serve(runtime) as port:
            for page in (
                "limit=0",
                "limit=201",
                "limit=1000000000",
                "limit=notanint",
                "offset=-1",
                "offset=100001",
                "offset=1000000000",
                "offset=" + ("9" * 5000),
            ):
                status, _, payload, _ = request(
                    port, "GET", f"/api/v1/terms?owner=alice&{page}"
                )
                assert status == 400, (page, status, payload)
                assert payload["error"]["code"] == "invalid_request"
            status, _, payload, _ = request(
                port,
                "GET",
                "/api/v1/terms?owner=alice&limit=200&offset=100000",
            )
            assert status == 200, payload
            assert payload["items"] == []
    finally:
        runtime.close()


def test_observation_limit_is_clamped_instead_of_draining_the_store(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        for _ in range(101):
            service.ingest(owner="alice", text="repeated observation")
        rows = runtime.retrieval.observations(
            "alice", scope="human", limit=10**9
        )
        assert len(rows) == 100
        with serve(runtime) as port:
            status, _, payload, _ = request(
                port,
                "GET",
                "/api/v1/observations?owner=alice&limit=1000000000",
            )
            assert status == 200
            assert len(payload["observations"]) == 100
    finally:
        runtime.close()
