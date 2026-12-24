# Data model

The main store is one SQLite database at `<home>/lexicon.db`, WAL mode, schema
version 7, with foreign keys enabled for every connection. A branch workspace
is a separate full store at `<home>/workspaces/<slug>/lexicon.db`, seeded from
main on first use. All timestamps are UTC epoch milliseconds unless a column
name ends in `_token` or `minute`.

The schema is in `src/atwintology/schema.sql`. Initialization migrates schema 1
through 6 forward to 7; an unknown `PRAGMA user_version` is refused rather than
guessed at. There is no down-migration. Schema 6 added the handoff checkpoint
and the owner taxonomy tables. Schema 7 adds `term_contentions` and the
language-event lookup index used by the contention guard. A workspace sidecar
`base.json` records the snapshot's maximum revision, sense and term ids; it is
not part of the main store.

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
| `senses` | current definition, definition vector and dimension, source/model/confidence, usage, running context vector, first/last seen, and the approved-revision pointer/at/by |
| `sense_revisions` | immutable definition rows with vector, source/model/confidence, observation id, observed/created time, accepted flag, optional note |
| `sense_approvals` | append-only approval/withdrawal decisions: owner, sense, exact revision, decision, steward, note, validation digest/triples, time |
| `sense_relations` | `equivalent` or `contrast` between two senses with an optional note |
| `v_sense_index` | mapping view: one sense row with its term, lexicon, current and approved revision columns for R2RML |

A `senses` row is the current meaning. Its `current_revision_id` points at one
`sense_revisions` row; updating a meaning appends a revision and moves the
pointer. An exact repeat with the same source, model, confidence, and note is a
no-op in history; a provenance-only change still appends a revision. A
definition whose vector falls outside the merge threshold creates a second
`senses` row instead. Definitions that differ by a negation marker or a clear
morphological negation (`not`, `no`, `un-`, `non-`, `anti-`, `-less`) do not
merge through the automatic path.

`senses.approved_revision_id` pins the revision a human approved. A later agent
or model revision moves `current_revision_id` but not the approved pointer; the
difference is surfaced as `approval_stale`. `approved_at` and `approved_by` are
the last decision, and `sense_approvals` is the complete log. A withdrawal
leaves `approved_revision_id` NULL and appends a `withdraw` row with a NULL
revision. The table is append-only; no row is edited or deleted by the service.
The current and approved revision pointers are both recorded; which one is
effective is a read-time governance choice. Current mode (default) uses the
current revision immediately and treats approval as an optional pinned baseline;
steward mode uses the approved revision and surfaces an unapproved current
meaning as a proposal. Read payloads expose `effective_definition`,
`effective_status` and `effective_revision_id` so the choice is explicit.

`sense_approvals` has one row per decision:

| Column | Meaning |
| --- | --- |
| `owner_id`, `sense_id` | the owner and sense the decision concerns |
| `revision_id` | the exact `sense_revisions` row for an approval; NULL for a withdrawal |
| `decision` | `approve` or `withdraw` |
| `approver` | `owner`, `human:<credential-id>`, `migration`, or the master label |
| `note` | optional 500-character note |
| `validation_digest`, `validation_triples` | the graph digest and triple count that the approval covered; NULL for withdrawals and migration-grandfathered rows |
| `created_at` | decision time |

The schema v5 migration grandfathers existing human-lane definitions: it inserts
one approval with the `migration` steward and the note "Grandfathered from the
human lane when approval became explicit." Agent and model definitions are not
grandfathered. New approvals from the service carry the validation digest and
triple count; the SHACL shape requires them except for the migration steward.

`source` is one of:

- `surface` — a provisional place for a used term. `definition` is empty,
  confidence defaults low, and the term is visibly marked provisional.
- `manual` — a person supplied the definition.
- `agent` — an agent supplied it.
- `import` — a definition came through the import/API path.
- `llm` — a configured chat model proposed it. The model id is retained.

`confidence` is supplied or defaulted provenance, not a calibrated probability.
`measured_confidence` is a derived indicator exposed on reads: a prior from the
declared confidence updated by usage count and the cosine between the current
definition vector and the running context centroid. It has no ground-truth
labels and is not an accuracy measurement. `usage_count` is the cumulative count
from occurrences. The context vector is a running normalized mean of observation
context vectors weighted by occurrence count; `context_count` is the sum of
those weights.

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
assign it. `assigned_by` is `single`, `context`, `abstain`, `ambiguous`, or
`none`; `similarity` is descriptive and is rebuilt by reindexing. A weak or tied
context match leaves `sense_id` empty while the term usage still counts; it does
not give the use to an arbitrary sense. Multiple occurrences of a term in one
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

The clarification queue has a cap of 250 open rows per owner. Once full, new
near-duplicate pairs are not queued and the ingest response carries a warning
rather than failing the observation. A resolved or dismissed pair is not asked
again while both senses keep their existing revisions; a later revision reopens
the question. An `equivalent` relation is used as a positive translation
relation, and a `contrast` relation blocks that mapping.

## Taxonomy

| Table | Purpose |
| --- | --- |
| `taxonomy_classes` | owner-scoped class: id, owner, name, normalized name, optional parent class, description, timestamps; unique `(owner_id, norm)` |
| `sense_classes` | assignment: sense id, class id, source, confidence, time; composite primary key |

A class belongs to one owner and may have a parent in the same owner. Deleting a
parent sets its children's `parent_id` to NULL; deleting a class removes its
assignments. A sense can be in several classes. The taxonomy is owner-scoped and
shared across lanes; the request boundary checks whether the principal may write
the sense's lane. Grid reads return the classes used by the view plus ancestor
classes and a node-to-class map; the semantic graph materializes these as
`atw:TaxonomyClass`, `skos:broader` and `atw:inClass` when the optional layer is
installed.

## Handoffs

| Table | Purpose |
| --- | --- |
| `handoffs` | id, owner, lexicon, credential, client id, actor kind/model, state JSON, canonical state digest, byte count, cursor sequence, note, time |

The state is a finite JSON object, stored whole or refused above 65,536 bytes.
`state_digest` is the SHA-256 of the canonical JSON. `cursor_seq` is the feed
position after the `handoff.created` event, so `GET /resume` defaults to the
delta after that event. Handoffs are owner-level and readable by any principal
that may read the owner; they are not a private per-agent mailbox. A new agent
uses the latest handoff plus the current meanings, taxonomy and open
clarifications.

## Workspaces

A branch workspace is a second SQLite store under
`<home>/workspaces/<slug>/lexicon.db`. It starts as an online backup of main and
the sidecar `base.json` records `base_revision_id`, `base_sense_id` and
`base_term_id`. There is no shared table between main and the branch. A merge
opens both stores, selects senses in the branch that have a `sense_revisions` row
newer than the base revision, and applies their effective definition to main as
a new revision. It does not copy observations, approval history or taxonomy
assignments. If main changed the same base sense since the snapshot, the default
`skip` merge leaves it alone and reports the conflict; `overwrite` is explicit.
The workspace directory name is a sanitized branch name plus a hash of the
original name; the original name is kept in the manifest.

## Credentials

| Table | Purpose |
| --- | --- |
| `credentials` | id, owner, kind (`human`/`agent`), optional model, label, SHA-256 token hash, token prefix, created/last-used/revoked timestamps |

The plaintext token is constructed from a version prefix and random bytes and is
returned once. Only its hash is stored in `token_hash`, which is unique. A
revoked row remains with `revoked_at` set, so revocation is durable and the
token cannot authenticate. `kind=agent` requires a model; `kind=human` forbids
one. Credentials do not own data; they scope a principal.

## Inbox

`inbox` is the durable write-behind queue. Rows hold the resolved owner/lexicon,
the serialized payload, an optional `request_key` plus payload `request_hash`
(unique per owner and key), status
(`pending`/`processing`/`done`/`error`), created/started/finished times,
`available_at`, a per-claim `lease_token`, attempts, and the stored error object.
Claims are committed before model work; a stale `processing` row becomes pending
after its lease. Only the holder of the current lease token can finish or fail
the row. `observations.inbox_id` is unique, so a crash after the observation
commit replays without creating a second observation. The inbox and observation
are separate committed transactions; the model call is not transactional.

## Language mesh

| Table | Purpose |
| --- | --- |
| `language_events` | append-only semantic delta: sequence, owner, lane, kind, term/sense/revision ids, actor, JSON payload, time |
| `language_acts` | typed agent act: id, owner, event sequence, sender lane/credential/kind/model, addressee owner/model/client, term/sense, act kind, short text, reply-to, request key, time |
| `agent_cursors` | last acknowledged event sequence per credential and client id, with last-seen/acked times |
| `term_contentions` | owner and normalized term, active cooldown, incident count/backoff, last incident/cleared time, last actor; shared across lanes |

`term_contentions` is keyed by `(owner_id, term_norm)` because a word has a
different `terms.id` in each lane. It is not a per-credential mute: the guard
counts distinct agent actors in the recent language-event window. The table is
advisory state for the current-mode guard; the language evidence remains in
`language_events`.

A language event is inserted in the same transaction as the sense change,
clarification, relation, approval, act, handoff or taxonomy change it describes.
A `sense.created`/`sense.revised` payload carries the term, definition, source,
model, confidence, and provisional flag; a clarification/relation payload carries
the two sense ids and the resolution; a `sense.approved`/`sense.withdrawn`
payload carries the sense and revision, the approver, the note and the validation
digest (with the target lane when it differs); an act event carries the act id,
kind, addressee, term/sense, and short text; a `handoff.created` payload carries
the handoff id, state digest, byte count and note; a taxonomy event carries the
class id/name and, for an assignment, the term, sense, class, source and
confidence. An observation that adds no sense emits no language
event. Reindexing emits none: it changes vectors, not meanings.

The event sequence is global and monotonic; the owner index is
`(owner_id, seq)`. Cursors are scoped to one credential plus one client id, so
one model credential can run several independent agents. `language_floor:<owner>`
in `meta` records the highest sequence removed by pruning; an older `since` is
reported as `resync_required`. The event log is a semantic delta and is not the
source of truth after pruning; the current lexicon is.

## FTS and embeddings

`sense_fts` is an FTS5 virtual table over `term`, `definition`, and unindexed
`lexicon_id`/`term_id`, with the Porter + Unicode tokenizer. It is rowid-aligned
to `senses.id` and is explicitly synchronized when a sense is created or its
current definition changes; it is not maintained by SQL triggers.
`sense_vector_log` records sense ids whose current vectors changed. The
in-process vector and clarification indexes consume that log incrementally; a
usage-only write changes the mutation epoch but not the vector log.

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
occurrence similarities, updates the metadata, clears the durable and in-memory
embedding caches, clears the clarification cache, writes the vector log, and
bumps the mutation epoch. It does not reassign past occurrences to different
senses. Read-path query embeddings use a bounded in-memory cache and do not write
the durable embedding table; write-path embeddings do.

Other metadata keys:

- `mutation_epoch` — incremented on term/sense/vector/approval mutations; used
  by the in-process vector and FTS caches.
- `calibration` — the pinned embedding space, the configured merge/assign/
  clarify/translation/retrieval thresholds, and a deterministic 256-definition
  pair baseline (p50/p90/p99). It is a reference record; the thresholds are not
  learned automatically.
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
- Retrieval scores are read-time; the vector index is updated incrementally from
  `sense_vector_log`, with a full rebuild on initialization, deletion, or an
  embedding-space change. Search returns the matched sense for a term, not the
  usage-dominant sense. A vector similarity below `retrieval_min` is not
  returned without a lexical match.
- The clarification cache is per lexicon, grows by capacity doubling, and is
  refreshed from `sense_vector_log`. The phrase index is cached by lexicon and
  highest term id.

## Size and concurrency

Each thread gets its own SQLite connection. Writes start with `BEGIN IMMEDIATE`
and are atomic; readers use WAL snapshots. Busy acquisition is retried a bounded
number of times, then the operation fails with `storage_busy` rather than
replaying a write that may have landed. Deletes use foreign-key cascades from
owners/lexicons/terms/senses; backups use SQLite's online backup API.

There is one database per home. The store is designed for a single-user local
service, not a multi-writer cluster. See [LIMITS.md](LIMITS.md) for measured
scales and the operational boundary.
