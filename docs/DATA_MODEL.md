# Data model

Storage is one SQLite database at `<home>/lexicon.db`, WAL mode, schema version
1, with foreign keys enabled for every connection. All timestamps are UTC epoch
milliseconds unless a column name ends in `_token` or `minute`.

The schema is in `src/atwintology/schema.sql`. The server refuses a database
whose `PRAGMA user_version` is not 1 rather than guessing at a migration.

## Ownership and lanes

| Table | Keys and columns |
| --- | --- |
| `owners` | `id` primary key, `label`, `created_at` |
| `lexicons` | `id` primary key, `owner_id`, `kind` (`human`/`agent`), `model`, `label`, timestamps |
| `terms` | `id`, `lexicon_id`, `norm`, `display`, `stem`, timestamps; unique `(lexicon_id, norm)` |
| `term_surfaces` | `(term_id, surface)` primary key, `count`, `first_seen` |

`lexicons` holds at most one human lexicon per owner and at most one agent
lexicon per `(owner, model)`. The lexicon id is stable and is the lane identity:

```text
human:<owner>
agent:<owner>:<model>
```

A collated view is not a row. It is a read-time combination of the rows for a
selected set of lexicons. There is no write path to a collated lexicon.

`terms.norm` is the unique normalized surface (Unicode NFKC, lowercased,
whitespace collapsed) for a word or phrase inside a lane. `terms.display` keeps
the most recently used surface. `term_surfaces` is the observed casing/diacritic
history and its counts. `terms.stem` is a display/retrieval hint; it does not
merge terms.

## Senses and revisions

| Table | Purpose |
| --- | --- |
| `senses` | current definition, definition vector and dimension, source/model/confidence, usage, running context vector, first/last seen |
| `sense_revisions` | immutable definition rows with vector, source/model/confidence, observation id, observed/created time, accepted flag, optional note |
| `sense_relations` | `equivalent` or `contrast` between two senses with an optional note |

A `senses` row is the current meaning. Its `current_revision_id` points at one
`sense_revisions` row; updating a meaning appends a revision and moves the
pointer. An exact repeat of the current definition is a no-op in history. A
definition whose vector falls outside the merge threshold creates a second
`senses` row instead.

`source` is one of:

- `surface` — a provisional place for a used term. `definition` is empty,
  confidence defaults low, and the term is visibly marked provisional.
- `manual` — a person supplied the definition.
- `agent` — an agent supplied it.
- `import` — a definition came through the import/API path.
- `llm` — a configured chat model proposed it. The model id is retained.

`confidence` is supplied or defaulted; it is provenance, not a calibrated
probability. `usage_count` is the cumulative count from occurrences. The context
vector is a running normalized mean of observation context vectors weighted by
occurrence count; `context_count` is the sum of those weights.

The sense vector is the normalized embedding of the definition (or of the
surface text while provisional). Vectors and their dimension live beside the
text so a store can be checked for a consistent embedding space.

## Observations, occurrences, and time

| Table | Purpose |
| --- | --- |
| `observations` | the utterance and provenance: owner, lexicon, author kind/name, model, role, source, conversation, text, observed/created timestamps, compact timestamp token, context vector/dim, metadata JSON |
| `occurrences` | one row per term in an observation, with raw surface, count, timestamp token, observed time, sentence context, assignment similarity and method, and optional sense |
| `term_minutes` | `(term_id, minute)` → count, the compact use history |
| `term_stats` | per-term total count, first/last seen, last update |

`observations` is the evidence record. Ordinary ingestion does not rewrite its
text; it may attach model warnings to `metadata`, and an explicit reindex
recomputes its context vector. The `metadata` object is size-capped and contains
the service's `atwintology` object (warnings, degraded, extracted).

`occurrences` records the term-level evidence and the context window used to
assign it. `assigned_by` is `single`, `context`, or `none`; `similarity` is
descriptive and is rebuilt by reindexing. Multiple occurrences of a term in one
observation are grouped into the occurrence's `count`.

`term_minutes` is why a term can show `202611210715-202611220700-…` without
scanning every occurrence. `timestamp_token(token, limit)` materializes sorted
UTC `YYYYMMDDHHMM` stamps with repetition; it reports `stamps`, `total`, and
`truncated` so a long-lived term cannot produce an unbounded string.

Trend buckets are derived from `term_minutes` at read time. Velocity is the
smoothed recent-half count divided by the prior-half count; it is a usage
signal, not a quality claim.

## Clarifications and relations

| Table | Purpose |
| --- | --- |
| `clarifications` | owner, lexicon, two sense ids, question, status (`open`/`resolved`/`dismissed`), resolution, note, timestamps |
| `sense_relations` | answer relation: `equivalent` or `contrast`, with note |

`clarifications` stores `a_sense_id < b_sense_id`; a partial unique index allows
one open question per unordered pair but permits a later question after the first
is resolved. Resolving with `same` writes an `equivalent` relation; `different`
writes a `contrast` relation with the note; `dismiss` writes neither. The service
does not merge or delete either term.

The clarification queue has a cap (250 open rows). Once full, new near-duplicate
pairs are not queued and the ingest response carries a warning rather than
failing the observation.

## Credentials

| Table | Purpose |
| --- | --- |
| `credentials` | id, owner, kind (`human`/`agent`), optional model, label, SHA-256 token hash, token prefix, created/last-used/revoked timestamps |

The plaintext token is constructed from a version prefix and random bytes and is
returned once. Only its hash is stored in `token_hash`, which is unique. A
revoked row remains with `revoked_at` set, so revocation is durable and the
token cannot authenticate. `kind=agent` requires a model; `kind=human` forbids
one. Credentials do not own data; they scope a principal.

## FTS and embeddings

`sense_fts` is an FTS5 virtual table over `term`, `definition`, and unindexed
`lexicon_id`/`term_id`, with the Porter + Unicode tokenizer. It is rowid-aligned
to `senses.id` and is explicitly synchronized when a sense is created or its
current definition changes; it is not maintained by SQL triggers.

`embedding_cache` is keyed by `(provider, model, kind, sha256)`. It stores the
dimension and float32 vector. The service pins the embedding metadata in `meta`:

```text
embed_provider
embed_model
embed_dim
```

The metadata is written at first initialization. A service started with a
different provider/model raises a configuration error rather than mixing
spaces. `atwintology reindex` is the explicit path: it re-embeds senses,
revisions, and observations in one transaction, rebuilds sense context means and
occurrence similarities, updates the metadata, clears the cache, and bumps the
mutation epoch. It does not reassign past occurrences to different senses.

Other metadata keys:

- `mutation_epoch` — incremented on term/sense/vector mutations; used by the
  in-process vector and FTS caches.
- `demo_owner:<owner>` — set to `1` when the owner was seeded by the synthetic
  demo. It is how reset refuses to erase a real owner.

## Derived values

- `ambiguity` on a term is the normalized Shannon entropy of its sense usage
  counts. One used sense, or a single sense, is 0.
- The 30-day `timeline` and `spark` series are read-time aggregations of the
  merged lanes; the `pragmatics` object aggregates speaker role, source, and
  author/model over stored occurrences. The stem is a display hint; observed
  surfaces and related forms come from `term_surfaces` and `terms.stem`.
- The grid vector for a term is the usage-weighted mean of its current sense
  vectors. It is projected to two dimensions with deterministic PCA; grid
  positions are a read-time view, never stored.
- A timestamp token is compact in `term_minutes`; the long string is materialized
  on read with a cap.
- Retrieval scores are read-time; the vector index is cache-keyed by
  `mutation_epoch` and rebuilt when the epoch changes.

## Size and concurrency

Each thread gets its own SQLite connection. Writes start with `BEGIN IMMEDIATE`
and are atomic; readers use WAL snapshots. Busy acquisition is retried a bounded
number of times, then the operation fails with `storage_busy` rather than
replaying a write that may have landed. Deletes use foreign-key cascades from
owners/lexicons/terms/senses; backups use SQLite's online backup API.

There is one database per home. The store is designed for a single-user local
service, not a multi-writer cluster. See [LIMITS.md](LIMITS.md) for measured
scales and the operational boundary.
