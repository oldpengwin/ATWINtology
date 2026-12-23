from __future__ import annotations

import threading

from conftest import FakeChat, FakeEmbedder, make_runtime


def test_concurrent_ingests_are_atomic_and_consistent(tmp_path):
    runtime = make_runtime(tmp_path, embedder=FakeEmbedder(), chat=FakeChat())
    try:
        threads = 4
        per_thread = 8
        barrier = threading.Barrier(threads)
        failures = []
        base = 1_800_000_000_000

        def worker(index: int) -> None:
            barrier.wait()
            for offset in range(per_thread):
                try:
                    runtime.service.ingest(
                        owner="alice",
                        text=f"thread {index} message {offset} rigorous",
                        observed_at=base + (index * per_thread + offset) * 60_000,
                        definitions=[
                            {"term": "rigorous", "definition": "thorough"}
                        ],
                    )
                except Exception as exc:  # noqa: BLE001
                    failures.append(exc)

        workers = [threading.Thread(target=worker, args=(index,)) for index in range(threads)]
        for thread in workers:
            thread.start()
        for thread in workers:
            thread.join()
        assert not failures, failures
        connection = runtime.service.db.connection()
        assert connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == threads * per_thread
        assert connection.execute(
            "SELECT COUNT(*) FROM occurrences o JOIN terms t ON t.id = o.term_id "
            "WHERE t.norm = 'rigorous'"
        ).fetchone()[0] == threads * per_thread
        assert connection.execute(
            "SELECT COUNT(*) FROM senses s JOIN terms t ON t.id = s.term_id "
            "WHERE t.norm = 'rigorous'"
        ).fetchone()[0] == 1
    finally:
        runtime.close()
