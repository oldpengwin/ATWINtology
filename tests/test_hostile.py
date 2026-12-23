from __future__ import annotations

import pytest

from atwintology.tokenize import normalize_term
from conftest import FakeChat, FakeEmbedder, make_runtime


BASE = 1_800_000_000_000


def test_sql_and_fts_operators_are_data_not_syntax(fake_runtime):
    service = fake_runtime.service
    service.ingest(
        owner="alice",
        text="rigorous review",
        observed_at=BASE,
        definitions=[{"term": "rigorous", "definition": "thorough"}],
    )
    for query in (
        "' OR 1=1 --",
        '" OR 1=1 --',
        "review'); DROP TABLE terms; --",
        "NEAR(rigorous unrelated)",
    ):
        result = fake_runtime.retrieval.search("alice", query=query, limit=5)
        assert isinstance(result["items"], list)
    assert service.db.connection().execute("SELECT COUNT(*) FROM terms").fetchone()[0] >= 1


def test_unicode_and_rtl_are_stored_without_loss(fake_runtime):
    service = fake_runtime.service
    service.define(owner="alice", term="שלום", definition="a greeting in Hebrew")
    service.define(owner="alice", term="café", definition="a coffee house")
    detail = fake_runtime.retrieval.detail("alice", term="שלום")
    assert detail["term"] == "שלום"
    assert detail["senses"][0]["definition"] == "a greeting in Hebrew"
    detail = fake_runtime.retrieval.detail("alice", term="café")
    assert detail["term"] == "café"


def test_html_like_text_is_kept_as_plain_data(fake_runtime):
    service = fake_runtime.service
    payload = "<script>alert('x')</script><img src=x onerror=alert(1)>"
    result = service.ingest(owner="alice", text=payload)
    assert result["observation_id"] == 1
    row = service.db.connection().execute(
        "SELECT text FROM observations WHERE id = 1"
    ).fetchone()
    assert row["text"] == payload
    # The API serves data; rendering is the UI's responsibility. Search tokenizes
    # the angle brackets away and finds the term as data, without executing it.
    found = fake_runtime.retrieval.search("alice", query="<script>", limit=5)
    assert isinstance(found["items"], list)


def test_definition_and_text_bounds_are_refused(fake_runtime):
    service = fake_runtime.service
    with pytest.raises(Exception):
        service.define(owner="alice", term="rigorous", definition="x")
    with pytest.raises(Exception):
        service.define(owner="alice", term="rigorous", definition="x" * 1001)
    with pytest.raises(Exception):
        service.ingest(owner="alice", text="x" * 20_001)
    with pytest.raises(Exception):
        service.ingest(
            owner="alice",
            text="message",
            definitions=[
                {"term": f"term{i}", "definition": "a meaning"}
                for i in range(65)
            ],
        )


def test_refuses_path_like_and_control_inputs(fake_runtime):
    service = fake_runtime.service
    with pytest.raises(Exception):
        service.ingest(owner="../../etc/passwd", text="hello")
    with pytest.raises(Exception):
        service.ingest(owner="alice", text="hello\x00world")
    with pytest.raises(Exception):
        normalize_term("bad/slash")
    with pytest.raises(Exception):
        service.create_credential("alice", kind="agent", model="\x00bad")


def test_wrong_types_are_refused_not_coerced(fake_runtime):
    service = fake_runtime.service
    with pytest.raises(Exception):
        service.ingest(owner="alice", text=42)
    with pytest.raises(Exception):
        service.ingest(owner="alice", text="hello", definitions="not a list")
    with pytest.raises(Exception):
        service.ingest(owner="alice", text="hello", definitions=[{"term": 1, "definition": "x"}])
    with pytest.raises(Exception):
        service.answer_clarification(1, resolution="maybe")
    with pytest.raises(Exception):
        service.define(owner="alice", term="gabagoo", definition="spawn agents", mode="update", sense_id="abc")


def test_duplicate_definition_is_idempotent_in_history(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        service = runtime.service
        first = service.define(owner="alice", term="rigorous", definition="thorough", mode="update")
        second = service.define(owner="alice", term="rigorous", definition="thorough", mode="update")
        assert first["changed"] is True
        assert second["changed"] is False
        detail = runtime.retrieval.detail("alice", term="rigorous")
        assert len(detail["senses"][0]["revisions"]) == 1
    finally:
        runtime.close()
