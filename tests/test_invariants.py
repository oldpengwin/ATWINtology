from __future__ import annotations

from atwintology.retrieval import VectorIndex
from atwintology.worker import LexiconWorker
from conftest import FakeEmbedder, make_runtime


class CountingEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        return super().embed(texts)


def test_worker_batches_model_calls(tmp_path):
    embedder = CountingEmbedder()
    runtime = make_runtime(tmp_path, embedder=embedder)
    try:
        for index in range(8):
            runtime.service.enqueue_ingest(
                owner="alice",
                text=f"The lantern number {index} is bright.",
                observed_at=1_800_000_000_000 + index * 1000,
            )
        before = embedder.calls
        worker = LexiconWorker(runtime.service, batch_size=8)
        summary = worker.run_once()
        assert summary["claimed"] == 8
        assert embedder.calls - before <= 2
    finally:
        runtime.close()


def test_incremental_vector_index_matches_a_fresh_rebuild(fake_runtime):
    service = fake_runtime.service
    service.define(owner="alice", term="alpha", definition="thorough")
    service.define(owner="alice", term="beta", definition="walking")
    service.ingest(owner="alice", text="thorough alpha")
    fake_runtime.retrieval.search("alice", query="thorough", limit=10)
    service.define(owner="alice", term="gamma", definition="spawn")
    service.ingest(owner="alice", text="walking beta")
    service.define(
        owner="alice", term="alpha", definition="rigorous", mode="update"
    )
    query_vector = service.models.embed(["walking"], kind="query", write_cache=False)[0]
    weights = {"human:alice": 1.0}
    incremental = fake_runtime.retrieval.index
    fresh = VectorIndex(service)
    fresh.refresh()
    left = [
        hit["sense_id"]
        for hit in incremental.search(
            query_vector, ["human:alice"], weights, limit=10
        )
    ]
    right = [
        hit["sense_id"]
        for hit in fresh.search(query_vector, ["human:alice"], weights, limit=10)
    ]
    assert left == right


def test_search_candidate_pool_scales_with_the_requested_limit(fake_runtime, monkeypatch):
    fake_runtime.service.define(owner="alice", term="bank", definition="thorough")
    index = fake_runtime.retrieval.index
    original = index.search
    requested = []

    def probe(*args, **kwargs):
        requested.append(kwargs.get("limit"))
        return original(*args, **kwargs)

    monkeypatch.setattr(index, "search", probe)
    fake_runtime.retrieval.search("alice", query="walking", limit=1)
    assert requested and requested[0] <= 64


def test_calibration_records_the_embedding_space_and_a_measured_baseline(fake_runtime):
    service = fake_runtime.service
    service.define(owner="alice", term="alpha", definition="thorough")
    service.define(owner="alice", term="beta", definition="walking")
    calibration = service.status()["calibration"]
    assert calibration["embedding_provider"] == "fake"
    assert calibration["configured"]["clarify_min"] == service.config.clarify_min
    assert calibration["measured"] is True
    assert calibration["baseline"]["pairs"] >= 1


def test_term_statistics_match_minutes_and_occurrences(fake_runtime):
    service = fake_runtime.service
    service.define(owner="alice", term="alpha", definition="thorough")
    for index in range(4):
        service.ingest(
            owner="alice",
            text="thorough alpha",
            observed_at=1_800_000_000_000 + index * 1000,
        )
    rows = service.db.connection().execute(
        "SELECT t.norm, COALESCE(ts.count, 0) AS stats, "
        "COALESCE((SELECT SUM(tm.count) FROM term_minutes tm WHERE tm.term_id = t.id), 0) "
        "AS minutes, "
        "COALESCE((SELECT SUM(o.count) FROM occurrences o WHERE o.term_id = t.id), 0) "
        "AS occurrences "
        "FROM terms t LEFT JOIN term_stats ts ON ts.term_id = t.id "
        "WHERE t.lexicon_id = 'human:alice'"
    ).fetchall()
    assert rows
    for row in rows:
        assert row["stats"] == row["minutes"] == row["occurrences"], row["norm"]


def test_two_voices_keep_separate_lanes_until_a_human_relation(fake_runtime):
    service = fake_runtime.service
    credential = service.create_credential(
        "alice", kind="agent", model="atlas-4b", label="dialogue"
    )
    principal = service.authenticate(credential["token"])
    service.define(owner="alice", term="roaming", definition="walking")
    service.define(
        owner="alice",
        scope="agent",
        model="atlas-4b",
        term="roaming",
        definition="meandering",
        principal=principal,
    )
    human = fake_runtime.retrieval.detail("alice", term="roaming")
    agent = fake_runtime.retrieval.detail(
        "alice", scope="agent", model="atlas-4b", term="roaming"
    )
    collated = fake_runtime.retrieval.detail(
        "alice", scope="collated", term="roaming"
    )
    assert human["lanes"][0]["senses"][0]["definition"] == "walking"
    assert agent["lanes"][0]["senses"][0]["definition"] == "meandering"
    assert len(collated["lanes"]) == 2
    assert {
        lane["senses"][0]["definition"] for lane in collated["lanes"]
    } == {"walking", "meandering"}
