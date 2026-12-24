# Performance and ceilings

The target for this pass was a large throughput and latency lift, with more
granular accuracy and a background worker that absorbs agent traffic. This page
states what was measured, what changed, and where the physical limits are. It
does not claim 1,000x end-to-end.

## Measured

Development machine: AMD Ryzen 9 3950X (32 logical processors), Windows 11,
Python 3.13.5, numpy, SQLite WAL, deterministic `hash-256` embeddings. The hash
embedder isolates storage, FTS, candidate search, clarification, and the grid
from learned-model latency. Real local embeddings add their own round trips.

`python benchmarks/benchmark.py --terms 2000 --observations 2000 --queries 50`:

| Metric | Measured range | Note |
| --- | --- | --- |
| define 2,000 terms | 4.4-6.8 s | the range is host-load variance |
| ingest 2,000 observations | 3.5-8.2 s | same workload, same host |
| grid projection | 0.19-0.24 s | 2,000 terms |
| warm search | 16-20 ms | limit 50 |
| SQLite file | 17 MB | includes indices and revisions |
| resident memory | 80 MB | benchmark process |

The earlier 3.54 s define reading was measured while the synthetic definitions
collapsed to identical vectors (digits were not tokenized), so clarification hit
the 250-row cap and stopped scanning. The current tokenizer keeps code and
number-bearing terms distinct, which exposed the true all-pairs cost. The cache
then removed the repeated database load and the per-insert full-matrix copy; the
remaining exact scan is still quadratic.

`python benchmarks/worker_benchmark.py --terms 2000 --observations 2000 --batch 64`:

| Path | Per item |
| --- | --- |
| direct synchronous ingest | 2.57-2.63 ms |
| async enqueue (validation + durable insert) | 0.14-0.23 ms |
| background worker (full ingest after dequeue) | 3.12-4.83 ms |

That is an 11-18x shorter producer wait, not an 11x total speedup. The worker
still applies one SQL ingest per transaction. Its model calls are prewarmed per
chunk; with the near-free hash embedder that extra pass costs more than it
saves, while a learned model avoids repeated round trips. Bursts above worker
capacity grow the queue; the queue is durable and its oldest-pending age is
visible.

`python benchmarks/mesh_benchmark.py --terms 2000 --page 100 --keep 1000`:

| Path | Measured |
| --- | --- |
| define 2,000 terms, with the language event in the same transaction | 5.26 s |
| first 100-event feed page (payloads parsed) | ~1 ms |
| tail 100-event feed page | ~1 ms |
| strict sync check | 23 µs |
| one typed act | under 1 ms |
| prune to 1,000 events | 13 ms |
| SQLite after prune / RSS | 10 MB / 58 MB |

The feed page is a keyset query on `(owner_id, seq)`, so the 100-event delta is
not a scan of the 2,000 terms. The benchmark measured a 2,000-term ledger with
one agent client, kept 1,000 events, saw `has_more` on the page, and got
`resync_required: true` with `min_cursor: 1001` for the old cursor after the
prune. This is local host-load data, not a capacity guarantee.

### Semantic layer probe

Measured on 2026-12-24 on the same host, Python 3.14.0, hash embeddings, against
the synthetic demo store: 154 terms, 155 senses, 48 revisions, 44 observations,
34 approvals. The graph was materialized without occurrences (4,582 triples,
including the T-Box).

| Path | Measured |
| --- | --- |
| materialize graph (no occurrences) | 0.23 s |
| SHACL (12 shapes) | 3.71 s |
| OWL-RL closure | 4.93 s |
| full validate (SHACL + OWL-RL + digest) | 8.52 s |

This is a demo-store probe, not a 2,000-term semantic benchmark. The SHACL
reverse-revision checks target `Definition` nodes so the cost tracks the smaller
revision set (9.16 s of SHACL before that change). Approval validates a focus
neighbourhood, not the owner, so an approval is cheaper than a full owner run.
The browser does not validate on page load; `ontology validate` and the
Semantics view's Run check are on-demand, and the SPARQL worker is bounded
separately (30 s, 1,000 rows). The OWL-RL closure is the dominant cost and grows
with the graph; it is reported rather than hidden behind a fixed timeout that
would claim a validation that never finished.

## What changed

- **Clarification scoring is vectorized and cached.** The service no longer
  reloads every sense vector for every definition. A per-lexicon cache is kept
  coherent through `sense_vector_log`, credential/owner changes, and reindex; it
  is preallocated and grows by capacity doubling instead of copying the whole
  matrix on every insert. The exact all-pairs dot remains for correctness.
- **The vector index is incremental.** `sense_vector_log` records changed sense
  vectors. Usage-only writes no longer rebuild the whole matrix; new and changed
  senses are applied to the in-process index. The full rebuild is reserved for
  initial load, deletions, and space changes.
- **Search summaries batch activity.** Per-term sparklines and 14-day windows
  were three SQL queries and a datetime conversion per minute row per result.
  Multi-term activity now uses two queries, and day keys come directly from the
  stored minute token.
- **Phrase lookup is cached by lexicon and highest term id.** A long vocabulary
  no longer rescans every multiword term on every observation.
- **Read paths do not write the embedding table.** Query embeddings use an
  in-process bounded cache; only ingest/define write the durable embedding
  cache. This removes the write after every search.
- **Search candidates scale with the page request.** A limit-1 lookup asks the
  vector and lexical candidate paths for 64 candidates instead of a fixed 500;
  a larger page asks for proportionally more, capped at 500. The old probe for
  this moved from expected-fail to a normal invariant test.
- **The worker prewarms its model calls.** Each claimed chunk embeds contexts,
  explicit definitions, and candidate surfaces once per kind, then the individual
  ingests reuse the provider memory cache. This reduces model round trips; the
  SQL apply and commit are still one item per transaction.
- **The worker is durable and supervised by `serve`.** `serve` starts a worker by
  default (`--no-worker` opts out). Claims carry a lease token; stale claims are
  recovered; transient provider/storage failures retry with exponential backoff
  up to five attempts; terminal errors retain their error object. Credentials are
  checked again at claim time. A crash after the observation commit replays
  through the unique `inbox_id` without creating a second observation.
- **Bounds are explicit.** One observation may introduce at most 512 distinct
  terms; one definition payload at most 64 definitions; batches at most 100;
  text at most 20,000 characters by default. The inbox exposes per-item status
  and errors.

## Ceilings

- A SQLite `NORMAL` commit costs roughly 30 microseconds on this machine; `FULL`
  costs about 0.59 ms. Moving a 2.5 ms ingest to a 2.5 microsecond ingest would
  be below the commit floor before any work is done.
- The exact 2,000 x 256 vector dot is about 0.16 ms. A 16 microsecond warm search
  would be below the exact dot alone. FTS, row materialization, scoring, JSON,
  and the embedding call must fit too.
- The learned embedding call dominates a real ingest; a local model round trip is
  tens of milliseconds, not microseconds.
- Clarification is exact all-pairs at high threshold. The cache removes database
  reloads and copies, but every new sense is still compared with the existing
  senses. Approximate nearest-neighbour candidates could reduce that scan while
  giving up exact recall; the product currently keeps exact recall.
- The worker is one SQL ingest per item. Model calls are prewarmed per chunk, but
  the apply and commit remain per item; batching those transactions is the next
  throughput lever and is visible as an expected-fail probe.

**Verdict:** 1,000x is not reachable end-to-end with exact embeddings and SQLite
on this machine. The measured gains are on the producer path (async queue),
clarification caching, incremental indexing, and per-query read work. The
realistic end-to-end range is single-digit to low-double-digit multiples for
these paths, not 1,000x.

## Reproduce

```sh
python benchmarks/benchmark.py --terms 2000 --observations 2000 --queries 50
python benchmarks/worker_benchmark.py --terms 2000 --observations 2000 --batch 64
python benchmarks/mesh_benchmark.py --terms 2000 --page 100 --keep 1000
python -m pytest -q
python tests/ui/run_smoke.py
```

The tests include fail-to-pass probes for the defects this pass found: multiword
usage, code-token tokenization, negation and morphological negation, sense
abstention, matched-sense search, a search score floor, relation-aware
translation, provenance-only revisions, per-owner clarification caps, measured
confidence, worker retry/lease behavior, crash replay, receipt lookup,
read-path cache hygiene, language-mesh cursors, typed acts, strict sync refusal,
owner scoping, idempotency, prune/resync, and schema 1–5 migrations. Model-call
batching in the worker is covered by a normal
invariant test. One expected-fail probe remains for per-item SQL commits. The
calibration record now stores the embedding space and a measured definition-pair
baseline beside the configured thresholds; the thresholds are not auto-learned.
