# Limits and measured behaviour

This file is the non-claim sheet. The engine is a single-user, local-first store.
The numbers below are measurements from one machine and one synthetic workload;
they are not guarantees.

## Measured scale

Machine: AMD Ryzen 9 3950X (32 logical processors), Windows 11, Python 3.13.5,
numpy; synthetic terms and observations; deterministic `hash-256` embeddings;
local SQLite in WAL mode. The hash embedder isolates storage, FTS, vector search,
and the semantic grid from model inference time. Real local embeddings add their
own latency and consume more memory.

| Ledger | Define time | Ingest time | Grid | Warm search | SQLite file | RSS |
| --- | --- | --- | --- | --- | --- | --- |
| 500 terms / 2,000 uses | 1.93 s | 0.91 s | 0.07 s | 15.7 ms | 5.6 MB | 51 MB |
| 2,000 terms / 8,000 uses | 3.54 s | 4.82 s | 0.20 s | 22.7 ms | 22 MB | 61 MB |

Search timing excludes the first query, which builds the vector index; that
first query added roughly 0.05–0.1 s at these sizes. "Uses" is the stored
occurrence count, not the number of observations. The 2,000-term row was
reproduced at 4.79 s ingest with 23.2 ms search on a repeat run. Reproduce with:

```sh
python benchmarks/benchmark.py --terms 2000 --observations 2000 --queries 50
python benchmarks/benchmark.py --terms 500 --observations 500 --queries 20
```

A 5,000-term / 20,000-use run also completed. Its define, grid, search, disk, and
memory results were stable (about 6.8 s, 0.4 s, 37 ms, 55 MB, 76 MB), but its
ingest time varied from about 18 s to 84 s across runs while the host was under
other load. That variance is why the 5,000-term ingest number is not used as a
capacity claim; the benchmark is a local observation, not a controlled
throughput guarantee.

With a real local model (`nomic-embed-text:latest` via Ollama, 768 dimensions)
on the same machine, a 100-term / 400-use ledger took 2.31 s to define, 2.16 s
to ingest, 0.025 s to project, and 21.8 ms per warm search, with a 2.7 MB store
and 50 MB RSS. This is a small sample of model round-trip cost, not a same-size
comparison with the hash rows.

The benchmark script and the machine/time details are in
[benchmarks/README.md](../benchmarks/README.md).

## Structural limits

- **One writer.** SQLite WAL allows concurrent readers, but writes serialize.
  The service retries a busy acquisition a bounded number of times, then returns
  `storage_busy`. It does not have a queue or a distributed lock.
- **No multi-user tenancy.** There is no account system, per-owner login, or
  quota. Loopback open mode is one machine's local trust boundary.
- **Linear vector search.** The in-process index computes cosine against the
  selected senses with a numpy matrix. There is no ANN index and no sharding.
  The index is rebuilt when `mutation_epoch` changes. Cost grows with the number
  of senses in the resolved view; the search numbers above are for these small
  synthetic ledgers.
- **The grid is a projection.** It is deterministic 2D PCA, not a distance-
  preserving embedding. Two close cells are a summary of current vectors, not a
  claim that the words are synonyms. Grid positions are recomputed, not stored.
- **Sense history is not a branch/merge DAG.** A sense has revisions; different
  meanings are separate senses. There is no operation to merge two senses or
  restore a prior revision. The record is inspectable; it is not a Git-like
  version tree.
- **Clarification detection is pairwise.** A new or changed sense is compared
  with other senses in its lexicon. The queue has a cap of 250 open rows; beyond
  that, new pairs are skipped with a warning. The comparison is vector
  similarity, not an adjudication by a model.
- **Minute-resolution timestamps.** The compact token is UTC
  `YYYYMMDDHHMM`. Multiple uses in one minute are stored as a count; the
  materialized token repeats the stamp rather than inventing sub-minute order.
- **No observation deduplication.** An ingest always appends. The same turn sent
  twice is two observations and two uses. There is no idempotency key.
- **No web corpus or external lookup.** Nothing fetches an encyclopedia, a
  search result, or a citation. The store is what you and your agents put into
  it.
- **Translations are lexical.** The source span matcher looks up known terms and
  phrases up to six words. Translation returns a rewritten term sequence and
  evidence; it is not a fluent paraphrase. Unknown terms are preserved.
- **Extraction is opt-in and bounded.** A chat model is asked for JSON; the
  service validates the response and rejects terms not present in the utterance.
  Extraction can fail; the observation is still stored with a degraded warning.
  It is not a guarantee that the model's meaning is correct.
- **The hash embedder is not semantics.** It is a deterministic baseline for
  tests and minimal installs. Do not treat hash-space neighbours as meaningful
  synonyms. Configure a local learned embedding model for real semantic use.
- **Embedding changes are explicit.** A store pins provider/model/dimension.
  Changing it requires `atwintology reindex` with the service stopped. Reindex
  is a single transaction over every vector and one backup; it is not an
  incremental online migration. It re-embeds definitions, revisions, and
  observations, and rebuilds context means and descriptive occurrence
  similarity, but it does not reassign past occurrences to different senses.
- **No encryption at rest.** The SQLite file and its backups are plain files.
  OS file permissions and full-disk encryption are your boundary.
- **No TLS on the built-in server.** Loopback is the intended transport. A
  non-loopback bind requires a token but still uses HTTP; put TLS in front of it
  if the network is untrusted.
- **No execution control.** Lanes and provenance record what was said. They do
  not sandbox, approve, or block agent actions. See [SECURITY.md](SECURITY.md).

## Agents and lanes

The lane is per **model id**, not per agent instance. Many agent processes that
share a model share `agent:<owner>:<model>`; use `author_name`, `conversation_id`,
`role`, and the observation text to distinguish instances or sessions. This keeps
the grid and collated view finite when many agents share a model.

A credential can read its owner's lexicons, including the human lane, and write
only its own model lane. If an agent must not read the person's lane, put it on a
different owner or a different store; lane separation here is write separation,
not read secrecy inside one owner.

The design creates one lane per distinct model id. Thousands of model ids are
representable as rows; the collated view, overview, and grid aggregate over
them. It has not been benchmarked with tens of thousands of distinct model lanes,
and the per-owner collated view would grow accordingly. The 5,000-term
measurement above is a single-lane vocabulary, not a 50,000-agent stress test.

## Engineering limits

- SQLite schema version 1 is the only supported version. There is no migration
  framework; an unknown `user_version` is refused.
- An embedding dimension is fixed per store until a deliberate reindex.
- The extraction/embedding calls are synchronous and bounded by timeouts. There
  is no job queue for model work.
- The UI targets a modern browser, has a responsive 390 px layout, and is a
  zero-build static client. It is not a native mobile application and has no
  offline install/service-worker mode.
- The browser smoke test requires Node.js plus Playwright. The Python suite uses
  `pytest` with numpy and the standard library.
- The store has no built-in scheduled backup. Use `atwintology backup` or a
  host-level backup tool.
- There is no automatic retention or compaction. Term minutes, observations,
  and revisions grow with use; archive or delete with SQL at your own risk, and
  take a backup first.

## What this system does not claim

It does not claim to be a general ontology reasoner, a knowledge graph, a
dictionary of record, a truth oracle, a bias detector, a model-evaluation
platform, an agent-execution sandbox, or a substitute for human judgement. It is
a durable, local, inspectable record of how words are used and how their
definitions change.
