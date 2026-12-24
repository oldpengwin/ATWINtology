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
| 2,000 terms / 8,000 uses | 4.4-6.8 s | 3.5-8.2 s | 0.19-0.24 s | 16-20 ms | 17 MB | 80 MB |

The ranges are host-load variance across repeat runs. Earlier readings were
lower only because a tokenizer bug collapsed synthetic definitions to the same
vector, letting the clarification cap stop the scan early; the current
tokenizer keeps code and number-bearing terms distinct. Search timing excludes
the first query, which builds the vector index; the incremental index then
applies only new or changed senses. "Uses" is the stored occurrence count, not
the number of observations. The worker benchmark measured a 0.14 ms enqueue
against a 2.57 ms direct ingest and a 3.12 ms worker item. See
[PERFORMANCE.md](PERFORMANCE.md) for the full table and the 1,000x ceiling.
Reproduce with:

```sh
python benchmarks/benchmark.py --terms 2000 --observations 2000 --queries 50
python benchmarks/benchmark.py --terms 500 --observations 500 --queries 20
python benchmarks/worker_benchmark.py --terms 2000 --observations 2000 --batch 64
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
  `storage_busy`. The durable inbox moves agent waits off the full ingest, but a
  single SQLite writer still applies every observation; there is no distributed
  lock.
- **No multi-user tenancy.** There is no account system, per-owner login, or
  quota. Loopback open mode is one machine's local trust boundary.
- **Linear vector search.** The in-process index computes cosine against the
  selected senses with a numpy matrix. There is no ANN index and no sharding.
  It is updated incrementally from `sense_vector_log`; a deletion still forces a
  full rebuild. Cost grows with the number of senses in the resolved view.
- **The grid is a projection.** It is deterministic 2D PCA, not a distance-
  preserving embedding. Two close cells are a summary of current vectors, not a
  claim that the words are synonyms. Grid positions are recomputed, not stored.
- **Sense history is not a branch/merge DAG.** A sense has revisions; different
  meanings are separate senses. There is no operation to merge two senses or
  restore a prior revision as the current revision. Approval can point at an
  older revision (the governed rollback), but the revision history itself is
  append-only. The record is inspectable; it is not a Git-like version tree.
- **Clarification detection is pairwise and exact.** A new or changed sense is
  compared with other senses in its lexicon. The queue has a cap of 250 open
  rows per owner; beyond that, new pairs are skipped with a warning. Current mode
  expires open questions older than `ATWINTOLOGY_CLARIFY_AUTO_EXPIRE_DAYS`
  (default 14) on the next queue/resume read, and an agent may answer
  `same`/`dismiss` only at or above `ATWINTOLOGY_CLARIFY_AGENT_MIN` (default
  0.97). The comparison is vector similarity plus a polarity guard, not an
  adjudication by a model. The cache removes database reloads; the all-pairs dot
  remains quadratic at very large vocabularies.
- **Durability is process-crash, not power-loss, by default.** The store uses
  SQLite WAL with `synchronous=NORMAL`. Committed rows survive a process crash;
  the last transaction may be lost on an OS or power failure. The inbox is the
  same database and has the same guarantee. `FULL` would cost materially more
  per commit and is not the default.
- **One observation has a term cap.** Up to 512 distinct terms per observation
  (including detected known phrases) are stored; a larger vocabulary is refused
  rather than silently truncated. Definitions remain capped at 64 per
  observation.
- **Minute-resolution timestamps.** The compact token is UTC
  `YYYYMMDDHHMM`. Multiple uses in one minute are stored as a count; the
  materialized token repeats the stamp rather than inventing sub-minute order.
- **Sync ingest is append-only; async has a request key.** A synchronous ingest
  always appends. An async ingest may carry an `Idempotency-Key` (or per-item
  `request_id`); the same owner and key with the same payload returns the same
  receipt, while a different payload is `409`. The transport is at-least-once;
  the observation effect is exactly-once through the unique `inbox_id`. The
  inbox row and observation are not one transaction, so a crash after the
  observation commit replays the receipt check; model calls are not transactional
  and may be recomputed before commit.
- **A handoff is bounded and is not a chat log.** `atwin_handoff` stores a finite
  JSON object whole or refuses it above 65,536 bytes; it never truncates. The
  state is model-written continuation data, not a transcript and not an
  instruction. `resume` returns the latest handoff plus a current snapshot of
  effective meanings and taxonomy, so it does not depend on unbounded feed
  history. Old handoffs are not automatically pruned; the latest one is the
  active checkpoint.
- **Branch workspaces are file snapshots, not a DAG.** A non-main
  `ATWINTOLOGY_WORKSPACE` is a separate SQLite file seeded from main on first
  use. No live inheritance exists after the seed; a later main change is seen
  only when a branch is deliberately recreated or a merge reports a conflict.
  The merge transfers a branch sense's effective definition into main as a new
  revision; it does not transplant observations, approvals, taxonomy assignments
  or deletions. `ATWINTOLOGY_DB` is a single explicit store and is rejected with
  a non-main workspace rather than silently bypassing isolation. The default `skip` refuses a sense that main changed since the
  snapshot. The base manifest's ids are only a marker; there is no three-way
  merge algorithm. Back up each workspace file separately.
- **The automatic harvest is best-effort extraction, not a complete vocabulary.**
  The hook reads a bounded tail of git diff/commit/transcript and sends it to the
  configured chat model. The content hash (through an inbox id) makes the
  observation effect exactly-once, and the text is capped at 12,000 characters
  per source. A missing chat model skips the harvest instead of storing an empty
  observation. It cannot recover a term that never appears in the scanned text,
  and it may extract a wrong definition. The hook is opt-in client code; a
  project without it gets no automatic extraction.
- **Taxonomy writes are owner-wide.** Classes are shared across lanes; the
  service checks the lane of the sense being classified. There is no update/reparent
  endpoint in this release; create a class with its parent, delete it, or assign
  and unassign senses. A class delete sets children to roots and removes its
  assignments. The grid overlay is bounded by the taxonomy classes used in the
  view.
- **The language mesh is a cursor pull, not a push queue.** `language/updates`
  reads one page (default 100, maximum 500) from the owner's event sequence; it
  is an index lookup, not a full-lexicon poll. There is no long-poll, SSE, or
  delivery guarantee while an agent is offline. A cursor below the pruned floor
  gets `resync_required` and must read the current lexicon. The event log grows
  with semantic changes and acts, not with observations; the master can prune it.
  There is no global per-agent rate limit or per-agent event quota. The term
  contention guard is a per-owner/per-word cooldown after repeated agent
  revisions or challenges (default 4 in 600 s, 900 s cooldown, incident backoff
  capped at 24 h); it does not stop a determined agent from using other words.
  The strict sync gate is a consistency control, not authentication. The default
  is on (`ATWINTOLOGY_AGENT_SYNC=off` disables it) with a lag of 64 shown events.
  A private meaning kept outside the feed cannot be detected.
- **No web corpus or external lookup.** Nothing fetches an encyclopedia, a
  search result, or a citation. The store is what you and your agents put into
  it.
- **Translations are lexical.** The source span matcher looks up known terms and
  phrases up to six words. Translation returns a rewritten term sequence and
  evidence; it is not a fluent paraphrase. Unknown terms are preserved.
- **Extraction is opt-in, bounded, and can run in the worker.** A chat model is
  asked for JSON; the service validates the response and rejects terms not
  present in the utterance. Extraction can fail; the observation is still stored
  with a degraded warning. It is not a guarantee that the model's meaning is
  correct. Async extraction is replayed if the worker retries before commit.
- **The semantic layer is optional and a materialized read, not a triple store.**
  Without the semantics extra, or with `ATWINTOLOGY_SEMANTICS=off`, the core
  lexicon, MCP, UI, taxonomy and handoff run and the semantic tools are omitted.
  With the extra, the A-Box is rebuilt from SQLite for a read or query. There is
  no graph store, graph index, or separate backup; the T-Box, shapes and mapping
  are versioned by content digest with the package. Validation and query
  materialize the owner (or a focus neighbourhood) in memory; cost grows with the
  rows and the OWL-RL closure. Two semantic operations run at once per service; a
  third waits up to ten seconds, then gets `503 busy`. Approval needs the
  semantic layer because it records a validation receipt; current-mode writes do
  not.
- **SPARQL is intentionally small.** Only SELECT and ASK run. The query is
  capped at 16,000 characters measured before trimming, 400 lines, 64 triple
  patterns, 1,000 rows (default 200) and 30 seconds. `SERVICE`, `FROM`,
  `REGEX`, `REPLACE`, unbounded property paths and SPARQL Update are refused.
  A query result is a snapshot with a digest, not a live subscription or a
  write path.
- **Approval validation covers the focus neighbourhood, not always the owner.**
  An explicit approval validates the sense, its term's other senses, and the
  relations/clarifications that connect it, plus the observations that evidence
  those revisions. `ontology validate` with no focus covers the owner. The normal
  define/ingest write does not validate; approval is where the reasoner runs. A
  graph that is invalid elsewhere may therefore still permit a focused approval;
  the owner-wide validate and the per-request validation report are the wider
  check. The validation digest names the graph that was checked.
- **The R2RML timestamp deviation remains.** SQLite stores epoch milliseconds;
  the materializer coerces them to `xsd:dateTime`. A generic R2RML processor
  would see integers unless a SQL view or RML-FNML transform is added.
- **The hash embedder is not semantics.** It is a deterministic baseline for
  tests and minimal installs. Do not treat hash-space neighbours as meaningful
  synonyms. Configure a local learned embedding model for real semantic use.
- **Thresholds are configured, not learned.** `sense_merge`, `sense_assign_min`,
  `sense_margin_min`, `clarify_min`, `translation_min`, and `retrieval_min` are
  global defaults with environment overrides. The service records the pinned
  embedding space and a measured definition-pair baseline (p50/p90/p99 of a
  deterministic 256-definition sample) beside them, so a different embedding
  space's distribution is visible, but it does not auto-tune the thresholds.
  Treat a threshold change after switching spaces as a deliberate calibration.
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

- SQLite schema versions 1 through 4 are migrated forward at initialization;
  an unknown `user_version` is refused. There is no down-migration. Schema v5
  adds the approval columns/table and the `v_sense_index` mapping view; a v4
  human-lane definition is grandfathered with the `migration` steward.
- An embedding dimension is fixed per store until a deliberate reindex.
- The inbox worker can run extraction and call the model outside the write
  transaction, with retry and lease recovery. One worker item is still one full
  ingest; batch model calls and stacked commits are not implemented.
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

It does not claim to be a general-purpose triple store, a cloud
knowledge-graph platform, a dictionary of record, a truth oracle, a bias
detector, a model-evaluation platform, an agent-execution sandbox, or a
substitute for human judgement. It is a durable, local, inspectable record of
how words are used and how their definitions change, with an explicit
open-standard semantic layer over that record and a human steward in control of
what is approved.
