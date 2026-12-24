# Architecture

## One sentence

Observations become terms; definitions become ranked senses with vectors; the
owner's written meaning can be mapped to an RDF graph that is checked by SHACL
and OWL-RL; a lexicon's senses become a moving, expanding grid with an optional
class overlay; a handoff checkpoint lets a fresh agent continue; and a
translation maps one lexicon's concepts into another lexicon's nearest senses.

## Goals and non-goals

**Goals**

- Keep a private, portable, inspectable dictionary on one machine.
- Separate a human's language from each agent model's language and expose a
  combined view without mutating either source.
- Preserve every definition revision and the evidence behind it.
- Work without an LLM if a definition is supplied; use a local model when
  configured; never require a vendor.
- Make the interface useful to a person and cheap to call from an agent.
- Be honest about what has been verified and what has not.

**Non-goals**

- Training, fine-tuning, or distilling model weights.
- Scraping a web encyclopedia or shipping a copyrighted lexicon.
- A cloud account, a hosted database, or background telemetry.
- A perfect natural-language rewriter. Translation is a transparent lexical
  transformation with concept evidence, not an LLM paraphrase.
- Supporting million-tenant concurrent writers from one laptop. The local
  service is a single-user, multi-agent store; the limits are measured and
  documented.

## Layers

```text
CLI / HTTP API / browser / MCP stdio / hook entry points
            |                         |
            |                    durable inbox
            |                         |
            |                    LexiconWorker
            |                         |
            +------------+------------+
                         |
                   LexiconService
              ingest  lookup  search  translate  clarify  grid
                  \     |       |        |        |       /
                   \    |       |        |        |      /
                 LexiconStore + VectorIndex + FTS5 + ModelGateway
                         |
                     SQLite WAL
                (one file per workspace, atomic)
```

| Module | Responsibility |
| --- | --- |
| `config.py` | environment, paths, validation, provider selection |
| `db.py` | schema, migrations, transaction, connection, bounds |
| `tokenize.py` | Unicode surface tokens, normalization, timestamp tokens |
| `providers.py` | embedding and definition gateways, local model health |
| `lexicon.py` | core ingestion, sense assignment, revisions, clarification, approval and validation gating |
| `semantics_gate.py` | optional-layer probe; returns a disabled state instead of importing RDFLib when the extra is absent |
| `semantics.py` | T-Box loading, mapping table, A-Box materialization (including taxonomy), OWL-RL/SHACL validation, R2RML, SPARQL worker |
| `ontology/` | `atwintology.ttl` (T-Box), `shapes.ttl` (checks), `mappings.ttl` (generated R2RML) |
| `grid.py` | PCA projection, grid dimensions, semantic cell assignment |
| `trends.py` | bucket aggregation, velocity, sparklines, stamp tokens |
| `retrieval.py` | FTS5 + vector search with reciprocal-rank fusion |
| `translate.py` | source-concept extraction and target rendering |
| `worker.py` | durable inbox claim, retry, lease, and ingest |
| `api.py` | local HTTP contract, auth, CSRF, static UI |
| `web/` | zero-build browser client |
| `taxonomy.py` | owner classes, parent links, sense assignments, taxonomy feed events, grid overlay |
| `workspace.py` | branch/worktree store snapshots, base manifests, definition-level merge into main |
| `harvest.py` | bounded, idempotent git/transcript/text extraction into an agent lane |
| `hooks.py` | Claude Code pre-turn delta and Stop harvest entry points |
| `mcp/` | stdio MCP attachment: one owner/lane, per-call auth, shared services; read-only default, explicit agent-lane write mode with the same sync gate |

## Core data model

`owners` and `lexicons` identify a person and the language lanes attached to
them. A lexicon id is stable:

- `human:<owner>` - what the person themselves said.
- `agent:<owner>:<model>` - what a specific model said to that person.

A combined view is never a row. It is a resolved set of lexicons with weights,
so a model can never contaminate the human lane by writing to it.

`terms` are unique per lexicon by normalized surface. `term_surfaces` keeps
observed casing/diacritic variants. `senses` own a definition, definition
vector, running context centroid, usage count, confidence, source, and the
approved-revision pointer. Each sense has many `sense_revisions`; the current
revision and the approved revision are explicit and every prior revision remains
inspectable. `sense_approvals` is the append-only decision log for those
approvals. `observations` retain the utterance, speaker,
role, source, model, timestamp, conversation, and context vector.
`occurrences` join an observation and a term once, with a count and the
context window used to assign it. `term_minutes` is the compact use history
that produces the timestamp token and all trend queries.

`clarifications` hold a question about two nearly identical senses. Their
answer becomes a `sense_relation`: `equivalent` or `contrast` with a note. The
relation is used by translation, and a later definition revision can reopen the
question. Current mode also has a bounded policy: open questions older than the
configured window are auto-dismissed on the next queue/resume read, and an agent
may answer a high-similarity pair as `same` or `dismiss`; `different` and steward
mode remain human decisions. The policy emits the same clarification events and
uses `system`/`agent` actors, so it is inspectable rather than silent.

`language_events`, `language_acts`, and `agent_cursors` are the agent language
mesh: an append-only owner-scoped semantic delta, typed grounded acts between
agents, and per-credential/client read cursors. The event row is written in the
same transaction as the sense change, clarification, relation, approval, or act
it describes. The strict gate uses the acknowledged cursor to refuse an agent
write that is too far behind. `term_contentions` adds a per-owner/per-word
cooldown after repeated agent revisions or challenges; it is shared across lanes
and can be cleared by the owner's lead lane or a human. The guard is a cooldown,
not a consensus vote: the cooldown makes the loop expensive and hands the tie to
the configured lead, while normal current-mode writes remain immediate.

`taxonomy_classes` and `sense_classes` hold owner-scoped classes, parent links
and sense assignments. The taxonomy is shared across lanes and read by both the
grid overlay and the optional semantic graph. `handoffs` holds a complete JSON
continuation checkpoint for the next agent, its canonical digest and the feed
cursor after the handoff event. A handoff is stored whole or refused above 65,536
bytes.

`workspaces` are not a table. A non-main `ATWINTOLOGY_WORKSPACE` selects a
second store under `<home>/workspaces/<slug>/`, and `build_runtime` seeds it from
the main store with the SQLite backup API on first use. The sidecar `base.json`
holds the snapshot's maximum revision/sense/term ids. `workspace.py` reads that
manifest and merges branch definition revisions into main; observations,
approval history and taxonomy are deliberately not transplanted. The branch and
main can be open at once because they are separate SQLite files, not two writers
on one file. A merge uses the target service's normal `define` path with a
master principal, so the target's embedding space and invariants still apply.

`inbox` holds async agent writes until `LexiconWorker` claims them. A claim
commits a lease token, status, and availability before any model call; the worker
finishes or fails only with that token. A replayed row checks the unique
`observations.inbox_id`, so the observation effect is exactly-once while the
transport is at-least-once.

All writes are in `BEGIN IMMEDIATE` transactions. Reads use WAL snapshots.
`meta.mutation_epoch` increments on any term/sense/vector/approval mutation. The
vector index is updated incrementally from `sense_vector_log`; the clarification
cache is refreshed from the same log. A usage-only mutation leaves the vector log
unchanged and does not rebuild the matrix.

## Ingestion state machine

```text
parse input
  -> reject bad owner / time / size / content type
  -> ensure owner and lexicon
  -> embed observation context
  -> tokenize and collect surface counts
  -> find known terms, create new terms
  -> definitions:
       explicit definitions: validate, embed, assign sense, append revision
       local extraction: ask model for terms+definitions, then same path
  -> for every term occurrence:
       choose sense by context similarity if ambiguous
       write occurrence and term_minutes and term_stats
  -> detect near-duplicate senses, create clarifications
  -> increment mutation epoch
  -> return observation, terms, warnings, degraded reason
```

Failures are explicit. An observation is not partially committed: all rows for
it land in one transaction. Model calls happen before the write transaction.
If a required embedding backend is down, the request fails with a labelled
error and no rows are written. If an optional extraction backend is down, the
ingest may proceed with explicit definitions and marks the response
`degraded` with a reason; the warning is also visible in the UI.

An async producer stops after validation and one durable inbox insert. The
worker later runs the same ingest path. It rechecks that the queued credential
was not revoked, and retries transient provider/storage failures with
exponential backoff; validation errors are terminal. `serve` starts a worker by
default, and `--no-worker` leaves supervision to a separate `atwintology
worker`.

## Timestamp token

Each observation has a UTC `YYYYMMDDHHMM` stamp. The term store aggregates the
same stamp by count in `term_minutes`; this is the compact form of the
timestamp stream. On read, a term can materialize the sorted stamps (with
repetition for a count) as a string. The API caps a materialized string and
reports `truncated` and `total` so a long-lived term cannot produce an
unbounded response.

Trend queries aggregate the minute rows into day, week, or month buckets.
Velocity compares the recent half-window with the previous half-window with a
+1 prior smoothing term. A rising word is not a claim about quality. A term
+ledger expands the store into a dense 30-day timeline for the word sheet; a
+collated view merges the per-lane series before rendering it.

The read side also derives a pragmatics distribution (speaker role, observation
source, and author/model) from the stored occurrences. Morphology is a display
hint, not a linguistic stemmer: observed surfaces are kept per term, and a
conservative stem hint links obvious forms for the related-forms list.

## Semantic layer and approval

SQLite remains the store of record. The semantic layer is a read-time view of it,
built around an explicit T-Box, a mapped A-Box and closed-world checks:

- `ontology/atwintology.ttl` is the T-Box: classes, RDFS kinds, OWL disjointness
  and property axioms. `HumanLexicon` and `AgentLexicon` are derived by
  `owl:hasValue` on `atw:kind`.
- `ontology/shapes.ttl` is the closed-world check: named shapes for the records,
  relationships, values and approvals.
- `semantics.py` holds the mapping table (the single source of truth for the
  A-Box), the materializer, the OWL-RL/SHACL validation, the R2RML renderer and
  the bounded SPARQL worker.
- `ontology/mappings.ttl` is generated from that table and pinned by a test. It
  is the interoperable map for another R2RML-capable tool.

The A-Box is not persisted. `build_graph` selects one owner's rows (or a focus
neighbourhood), maps them to named resources, joins foreign keys through a parent
index, adds the inverse and derived relation triples, merges the T-Box and
computes a digest. A missing parent is counted as a dangling reference and
reported. The graph is validated by pyshacl and then closed by the OWL-RL
reasoner. Functional-property `owl:sameAs` inferences are surfaced as warnings;
the service never merges two resources on them. The graph digest is a content
hash, not a signature.

The semantic layer is an optional extra. `semantics_gate.load_semantics` probes
it at runtime; `off` or a missing extra produces a disabled state rather than an
import failure. The API, CLI, MCP, UI, taxonomy, grid, handoff and sync gate all
work without it. When present, the graph includes the owner taxonomy as
`atw:TaxonomyClass`, `atw:inClass` and `skos:broader`.

Writes do not rebuild the graph, and a definition write does not approve
itself; the normal write path does not run the reasoner. An explicit approval
validates the sense's focus neighbourhood in its own transaction. If SHACL, OWL
consistency or the dangling check fails, the transaction rolls back and the HTTP
API returns `422 validation_failed` with the report. Approval is optional in
current mode (the default) and authoritative in steward mode; an agent credential
cannot approve. The current and approved pointers, the append-only
`sense_approvals` log, and the `sense.approved`/`sense.withdrawn` language
events are the governance record. Read payloads expose `effective_definition`,
`effective_status` and `effective_revision_id` so the mode is never implicit.

SPARQL runs in a separate process on a read-only SQLite connection, with bounded
characters, lines, patterns, rows and wall time. It cannot write and cannot reach
another owner. The hot lookup path still reads SQLite directly; describe,
validate, export and query pay the materialization cost only when called. The
full normative account and the deviations are in [ONTOLOGY.md](ONTOLOGY.md).

## Semantic grid

The grid is a square-ish plate, not the semantic graph. Edges are deliberately
absent from this projection: two terms with similar vectors are close even if
they came from unrelated contexts. The written meaning is the RDF graph above;
the grid is a 2D view of its vectors for people.

For `n` occupied terms, dimensions are grown in the observed sequence:

- 1 term: 1x1
- 2: 1x2
- 3-4: 2x2
- 5-6: 3x2
- 7-9: 3x3
- 10-12: 4x3
- 13-16: 4x4
- then alternate one width and one height.

Algorithmically: start at 1x1; add one height for the second cell; then add
width to reach 2x2; from there alternate width and height while capacity is
below `n`. The grid therefore grows rightwards and downwards without leaving a
large empty region.

Placement:

1. Each term has one vector: the usage-weighted mean of its current sense
   vectors, with the dominant sense weighted most.
2. The matrix of term vectors is centered; the first two principal components
   become normalized `(x, y)`. Signs are fixed deterministically by the
   largest-magnitude loading.
3. Terms are ordered by `(y, x)` so positions close in meaning remain close in
   the ordering.
4. They fill cells in row-major order. The number of cells is the grown
   capacity; cells beyond `n` are empty.

All of this runs on read and is deterministic for a given vector set. A
definition change changes a term's vector and therefore can move it. "Reflow"
is not random; it is the same function with new inputs. The browser animates
cells from their previous coordinates when the same view is refreshed. The same
grid also receives the owner taxonomy: shared-class ropes join senses, dashes
join class parents, and a class hub sits at the centroid of its members. The
overlay is computed from SQLite and does not require the semantic layer. It is
drawn under the labels so a word stays readable while its class path remains
visible.

## Retrieval

Hybrid retrieval returns sense-level candidates:

1. FTS5 matches quoted query tokens against `sense_fts` (term plus current
   definition), filtered to the resolved lexicons.
2. The vector index computes cosine similarity against current sense vectors;
   candidates below `retrieval_min` are dropped.
3. Reciprocal-rank fusion combines both with `k = 60`, preserving the
   original lexical and semantic scores.
4. Results are de-duplicated to the best sense per term, and the word row shows
   the sense that actually matched rather than the usage-dominant sense.

The vector index is in-process and uses one contiguous float32 matrix for numpy
dot products. It is updated incrementally from `sense_vector_log`; the full
matrix is rebuilt only on initialization, deletion, or an embedding-space
change. The cache is bounded by the number of senses in the store. Query
embeddings use a bounded in-memory cache and do not write the durable embedding
table; only ingest/define do. The limits file records the measured range.

## Translation

Translation is concept-first and transparent.

1. Resolve source and target lexicon sets.
2. Match the longest known term spans from the source set in the input text.
3. For each match, choose the source sense with the highest context + definition
   similarity.
4. If the exact term exists in the target with a compatible sense, it is a
   strong prior, but a clearly closer qualified equivalent wins. Rank target
   senses by combined definition/context cosine.
5. A human `equivalent` relation is a positive relation; a `contrast` relation
   blocks the mapping. Accept a mapping above the translation threshold; render
   it. Below the threshold, preserve the source term and carry the unmatched
   concept in the response rather than inventing a synonym.
6. Return the translated text, ordered `concepts`, ordered `mappings`, and a
   list of `unmapped` spans.

No external service is involved. The caller can use the returned concepts to
render a fluent sentence with any model it likes.

## Clarification

A new sense is compared with other senses in the same lexicon using a cached
exact matrix. If the two definitions are above the near-duplicate threshold
(default 0.93), belong to different terms, and do not contradict on a negation
or clear morphological negation, the service opens one clarification for the
unordered pair. The queue is capped per owner. The same open pair is never
queued twice; a resolved or dismissed pair is not asked again while both senses
keep their current revisions. Answers:

- `same`: record an `equivalent` relation and resolve.
- `different`: record a `contrast` relation with the person's note.
- `dismiss`: resolve without a relation.

The relation drives translation and can reopen the question after a later
revision. The system does not silently merge those terms.

## Agent language mesh

The mesh is a feed, not a message queue. Every semantic change and every typed
agent act appends a `language_events` row; agents read the owner's delta from
their cursor, acknowledge it, and then write. The act is grounded in a term or
sense and carries an optional addressee and short note. The strict gate compares
the acknowledged cursor with the owner's latest event (default lag 64) and
refuses an agent write with `409 language_sync_required` when the agent has not
synced. The Bridge page exposes cursors and lag.

A new agent does not poll the whole lexicon. It resumes from its stored cursor,
paging at most 500 events. A handoff checkpoint gives the fresh agent the full
continuation state plus the feed position after the handoff event; `resume`
returns the handoff, the later delta, the current effective meanings, the
taxonomy and open clarifications. The master can prune old events; a cursor
below the pruned floor gets `resync_required` and the agent must read the current
meanings. The event log is semantic, so usage-only observations do not grow it.
This is the scale boundary: the read is a keyset page, not a full store scan, and
the private "tunnel" becomes an explicit, auditable act. See
[LANGUAGE_MESH.md](LANGUAGE_MESH.md).

## Security boundaries

- The service binds loopback by default. A non-loopback bind requires an access
  token; the server refuses to start otherwise.
- If `ATWINTOLOGY_TOKEN` is set, all `/api` calls require `Authorization: Bearer`.
- State-changing browser requests with an `Origin` must match the service's own
  origin (or an explicit allowlist). Requests without an Origin are CLI/agent
  calls.
- Request bodies are capped, JSON is parsed once, and error bodies use fixed
  labels. Remote model error strings are not copied into responses or logs.
- No data endpoint accepts a path. Lexicon ids and owners are validated against
  an allowlist of characters; data paths derive from the configured home and
  static assets from the package's web directory.
- The UI renders untrusted strings with DOM text nodes, never `innerHTML`.
- SQL uses named parameters for every value. FTS query text is quoted token by
  token.
- Credentials are stored only as SHA-256 token hashes plus non-secret metadata;
  the plaintext token is shown once at issue time.
- The language mesh is owner-scoped: a non-master credential reads and acts only
  for its own owner. An act's sender is derived from the principal, not the body.
  An agent's cursor is a coordination label inside its credential; it is not a
  claim of model identity. Another agent's act is untrusted data, never an
  instruction.

## Failure and concurrency model

- SQLite connection per thread, WAL, foreign keys on, busy timeout 8s.
- Write transactions retry only for `SQLITE_BUSY` on acquisition, then raise
  a labelled error. They never auto-repeat a write that may have landed.
- Embedding/generation calls have timeouts. Async work can run in the durable
  worker; its transport is at-least-once, while the unique `inbox_id` makes the
  observation effect exactly-once and the claim lease prevents an old worker
  from overwriting a newer state. Model calls are not transactional.
- A failed transaction rolls back entirely. The response says what failed;
  no partial success is returned as success.
- `mutation_epoch` and all affected rows commit atomically; `sense_vector_log`
  and `inbox` commits are separate where noted.

## Repository boundaries

- `src/atwintology/` is shipped code. Tests live only under `tests/`.
- `skill/SKILL.md` is the vendor-neutral agent instruction.
- `docs/` owns architecture, API, data model, security, and measured limits.
- No third-party source text, personal data, or external design reference is
  copied into the product.
