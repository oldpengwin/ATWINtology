# Benchmarks

`benchmark.py` builds a synthetic ledger in a temporary directory and reports
the cost of:

- defining `N` terms with one definition each;
- ingesting `M` observations, each containing four terms;
- projecting the current definitions onto the grid;
- a first (cold index) search and a set of warm searches;
- one overview computation;
- SQLite file size and process RSS.

It uses no external network and leaves no data behind.

## Reproduce

```sh
python benchmarks/benchmark.py --terms 2000 --observations 2000 --queries 50
```

The default embedding provider is `hash` (256 dimensions), which isolates
storage, FTS, vector search, and the grid from model inference. To exercise a
configured local embedding model instead:

```sh
python benchmarks/benchmark.py --terms 1000 --observations 1000 --queries 20 \
  --provider ollama --model nomic-embed-text
```

The script uses `ATWINTOLOGY_CLARIFY_MIN=1.0` and an LLM provider of `none` so
that the benchmark is not dominated by model calls or clarification questions.
It is a local measurement, not a controlled capacity test.

## Results on the development machine

Ryzen 9 3950X (32 logical processors), Windows 11, Python 3.13.5, `hash-256`.

| Terms | Uses | Define | Ingest | Grid | Warm search | SQLite | RSS |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2,000 | 8,000 | 4.4-6.8 s | 3.5-8.2 s | 0.19-0.24 s | 16-20 ms | 17 MB | 80 MB |
| 100 (Ollama nomic-embed-text, 768d) | 400 | 2.31 s | 2.16 s | 0.025 s | 21.8 ms | 2.7 MB | 50 MB |

The 2,000-term range is host-load variance across repeat runs. Earlier readings
of 3.5 s define / 4.8 s ingest were taken while a tokenizer bug collapsed the
synthetic definitions to identical vectors, so the clarification queue hit its
cap and stopped scanning. The current tokenizer keeps code and number-bearing
terms distinct; the cache removed repeated vector reloads, and the remaining
exact all-pairs dot is still quadratic. The 100-term row is a model-round-trip
sample, not a same-size comparison with the hash rows.

## Worker benchmark

```sh
python benchmarks/worker_benchmark.py --terms 2000 --observations 2000 --batch 64
```

This runs direct ingest and the inbox worker on two empty stores with the same
texts. On this machine the producer waited 0.14-0.23 ms per async enqueue
against about 2.6 ms for direct ingest; the worker then spent 3.12-4.83 ms per
item applying the full ingest. The async path shortens the producer's wait; it
does not remove the worker's work. Model calls are prewarmed per chunk, but the
SQL apply stays per item. See [../docs/PERFORMANCE.md](../docs/PERFORMANCE.md)
for the ceiling and the 1,000x verdict.

## Language mesh benchmark

```sh
python benchmarks/mesh_benchmark.py --terms 2000 --page 100 --keep 1000
```

This creates 2,000 definitions, then times the first feed page, a tail page from
the last 100 events, the strict sync check, one typed act, and a prune that keeps
1,000 events. On this machine: 5.26 s to define 2,000 terms (the language event
is written in the same transaction), about 1 ms for either 100-event page (both
with `has_more` and payload parsing), 23 µs for the strict check, one act in
under a millisecond, 13 ms to prune, 10 MB SQLite file, 58 MB RSS. After the
prune the old cursor reports `resync_required: true` and `min_cursor: 1001`.
The feed page is a keyset read on `(owner_id, seq)`, not a scan of the 2,000
terms. This is a local measurement, not a capacity guarantee.

## What the numbers mean

- "Define" includes embedding one definition and the near-duplicate clarification
  scan. It does not include a chat model.
- "Ingest" includes one context embedding and four term occurrences per
  observation, but no definition extraction.
- "Warm search" is after the vector index has been built. The index is updated
  incrementally from `sense_vector_log`; a deletion or space change forces a
  rebuild.
- The search index is a dense numpy matrix over the selected senses. It is not an
  ANN index; memory and time grow linearly with the number of senses. Query
  embeddings use the bounded read cache and do not write the durable embedding
  table.
- RSS includes the Python process and numpy. The SQLite file size does not include
  the WAL at the moment of measurement.

The limits this establishes, and the limits it does not, are in
[../docs/LIMITS.md](../docs/LIMITS.md).
