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
| 500 | 2,000 | 1.93 s | 0.91 s | 0.07 s | 15.7 ms | 5.6 MB | 51 MB |
| 2,000 | 8,000 | 3.54 s | 4.82 s | 0.20 s | 22.7 ms | 22 MB | 61 MB |
| 2,000 (repeat) | 8,000 | 3.48 s | 4.79 s | 0.19 s | 23.2 ms | — | 60 MB |
| 100 (Ollama nomic-embed-text, 768d) | 400 | 2.31 s | 2.16 s | 0.025 s | 21.8 ms | 2.7 MB | 50 MB |

A 5,000-term / 20,000-use run also completed: define about 6.8 s, grid about
0.4 s, warm search about 37 ms, store about 55 MB, RSS about 76 MB. Its ingest
time was unstable on this shared host (about 18 s in a quiet run, 49 s and 84 s
under other load). Treat that as a warning about measuring on a busy machine,
not as a throughput claim. The stable 2,000-term row is the one quoted in the
project README.

The 100-term row uses a real local embedding model over Ollama on the same
machine. It shows the model round-trip cost on a small ledger; it is not a
same-size comparison with the hash rows.

## What the numbers mean

- "Define" includes embedding one definition and the near-duplicate clarification
  scan. It does not include a chat model.
- "Ingest" includes one context embedding and four term occurrences per
  observation, but no definition extraction.
- "Warm search" is after the vector index has been built. The first search at
  2,000 terms took roughly 0.05 s to build the index on this machine.
- The search index is a dense numpy matrix over the selected senses. It is not an
  ANN index; memory and time grow linearly with the number of senses.
- RSS includes the Python process and numpy. The SQLite file size does not include
  the WAL at the moment of measurement.

The limits this establishes, and the limits it does not, are in
[../docs/LIMITS.md](../docs/LIMITS.md).
