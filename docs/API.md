# HTTP API

Base URL: `http://127.0.0.1:8755/api/v1` (the port is set by
`ATWINTOLOGY_PORT`). The service is JSON over HTTP; there is no SDK to install.

## Authentication

If `ATWINTOLOGY_TOKEN` is set when the server starts, every `/api/v1` call
requires:

```http
Authorization: Bearer <master-token>
```

A scoped credential from `POST /credentials` or `atwintology token create` is
also accepted. With no `ATWINTOLOGY_TOKEN`, the service is in local open mode and
no header is required.

A principal can be:

- **master** — the configured `ATWINTOLOGY_TOKEN`; can read and write every
  owner and issue/revoke credentials.
- **human** — a credential scoped to one owner; can read that owner and write
  only `human:<owner>`.
- **agent** — a credential scoped to one owner and one model; can read that
  owner and write only `agent:<owner>:<model>`.

A scoped credential cannot create another credential, create an owner, seed a
demo, or set the lead lane. An agent credential may resolve a clarification in
current mode only as `same` or `dismiss` at or above the configured similarity
threshold; `different` and steward-mode resolutions remain human-only. An agent
credential cannot approve or withdraw a definition; a human credential can do so
for its own owner, and the master can for any owner. A contradictory `owner`,
`model`, or `author_kind` is rejected with `403`, not silently replaced. The
master token can cross owner boundaries.

`GET /api/v1/health` is the only endpoint that is always public. It reports
whether auth is required, the active `governance` mode, whether the optional
semantic layer is available, and (when authenticated) the version. It never
returns a token or a path.

## Views

Most reads take:

| Query | Values | Default |
| --- | --- | --- |
| `owner` | lowercase owner id | required |
| `scope` | `human`, `agent`, `collated` | `human` |
| `model` | model id; required for `scope=agent` | — |

- `human` reads `human:<owner>`.
- `agent` reads `agent:<owner>:<model>`.
- `collated` reads every lexicon for that owner, plus one model lane when
  `model` is supplied. It is read-only.

The semantic endpoints are owner-wide: `/ontology`, `/ontology/validate`,
`/ontology/export`, `/ontology/mappings`, `/ontology/sparql`, `/approvals` and
`/approve` take `owner` and do not take `scope` or `model`. They still require a
principal that may read that owner. Approval has the additional human-only rule
below. The semantic layer is optional: with `ATWINTOLOGY_SEMANTICS=off`, or when
the extra is not installed, `/ontology` returns an `enabled: false` payload with
the install command and `/ontology/validate`, `/ontology/export`,
`/ontology/mappings`, `/ontology/sparql` and `/approve` return `503
semantic_unavailable`. `/approvals` history remains available without the layer;
`/approve` needs it because it records a validation receipt. The rest of the
API, MCP, taxonomy and handoff do not require it.

## Governance modes

`ATWINTOLOGY_GOVERNANCE=current` is the default. A newly written revision is
effective immediately; approval is an optional pinned baseline. Every sense
payload and every list item carries `effective_definition`, `effective_status`
(`current`, `approved`, `proposal`, or `provisional`) and `effective_revision_id`
alongside the raw `definition`, `approved_definition` and approval flags.

`ATWINTOLOGY_GOVERNANCE=steward` makes the approved revision effective when one
exists, and labels an unapproved meaning `proposal`. `approval_stale` is still
reported when a newer revision exists. Approval remains a human action; an agent
credential cannot approve or withdraw. The mode is a server setting, not a
per-request override.

## Read endpoints

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/health` | name, auth flag, governance mode, semantic availability, and (when authenticated) version |
| GET | `/me` | the caller's principal and auth state |
| GET | `/status` | counts, model status, queue counts, the calibration record, and the language-mesh summary; non-master callers get their owner only |
| GET | `/owners` | owners visible to the caller |
| GET | `/lexicons?owner=` | lexicons and weights for an owner |
| GET | `/overview?owner=&scope=&model=` | counts, movers, recent evidence, clarifications, grid summary |
| GET | `/terms?owner=&scope=&model=&q=&sort=&limit=&offset=` | a page of terms; `q` switches to hybrid search |
| GET | `/term?owner=&scope=&model=&term=` | one term: senses, revisions, evidence, timestamp token, dense 30-day timeline, pragmatics, stem/forms, lanes, entropy |
| GET | `/observations?owner=&scope=&model=&limit=` | recent observations (max 100) |
| GET | `/grid?owner=&scope=&model=` | current plate: dimensions, capacity, empty cells, nodes |
| GET | `/clarifications?owner=&status=&limit=` | the distinction queue (`open`, `resolved`, `dismissed`); current-mode stale items are auto-dismissed before the listing |
| GET | `/queue?owner=` | inbox counts, total, oldest pending age, last finish |
| GET | `/queue/{id}` | one inbox receipt: status, attempts, availability, error |
| GET | `/credentials?owner=` | credential metadata, never a token; a scoped credential sees only itself |
| GET | `/language/updates?owner=&since=&client=&limit=` | owner-scoped language-event delta; omit `since` to use the acknowledged cursor |
| GET | `/language/agents?owner=` | each agent instance's cursor, lag, last-seen time, and revocation state |
| GET | `/resume?owner=&scope=collated&since=&limit=&term_limit=&term_offset=` | latest handoff, feed delta, effective meanings, taxonomy and open clarifications |
| GET | `/lead?owner=` | the owner's configured lead agent lane, or null |
| GET | `/taxonomy?owner=` | owner taxonomy classes with parent links and paths |
| GET | `/ontology?owner=` | T-Box classes, reused vocabularies, properties, SHACL rules, mapping file and digests (requires the semantic layer) |
| GET | `/ontology/validate?owner=&occurrences=` | SHACL + OWL-RL report, inferred `owl:sameAs`, contradictions, dangling references and graph digest |
| GET | `/ontology/export?owner=&format=&occurrences=` | Turtle (`turtle`), N-Triples (`nt`), RDF/XML (`xml`) or JSON-LD (`json-ld`) |
| GET | `/ontology/mappings?owner=` | the generated R2RML mapping as Turtle |
| GET | `/approvals?owner=&sense_id=&limit=` | the append-only approval log, newest first |

`sort` is `usage`, `recent`, or `alpha`. `limit` is 1–200 for term pages;
`offset` is 0–100,000. A search query is capped at 500 characters. The search
fuses FTS5 lexical hits with vector hits using reciprocal-rank fusion. Each word
result shows the sense that actually matched, not the usage-dominant sense. A
vector-only candidate below `ATWINTOLOGY_RETRIEVAL_MIN` is dropped.

`/term` includes `ambiguity`, the normalized Shannon entropy of the term's sense
distribution. It is 0 when only one sense has usage. It is a description of
current usage, not a claim about a speaker's mental state.

## Write endpoints

All write bodies are JSON with `Content-Type: application/json`.

### `POST /ingest`

```json
{
  "owner": "alex",
  "text": "Review the trace, then ship.",
  "author_kind": "human",
  "author_name": "Alex",
  "role": "user",
  "source": "chat",
  "observed_at": "2026-12-22T09:00:00Z",
  "definitions": [
    {"term": "trace", "definition": "the recorded path of a run", "confidence": 0.9}
  ],
  "extract": false,
  "metadata": {"channel": "desk"}
}
```

Returns `201` with `observation_id`, `owner_id`, `lexicon_id`, `timestamp_token`,
`terms`, `definitions`, `changed_senses`, `warnings`, and `degraded`. Up to 64
definitions may be attached, and one observation may introduce at most 512
distinct terms. Up to 20,000 characters of text are accepted by default; it is
configurable with `ATWINTOLOGY_MAX_TEXT`.

Add `"async": true` to enqueue instead of waiting for the full ingest. The
response is `202` with a receipt id, owner, lexicon, status, and a
`deduplicated` flag. The worker applies the same lane and credential checks and
rechecks credential revocation at claim time. The per-item state is available at
`GET /queue/{id}` and the aggregate at `GET /queue?owner=`.

`Idempotency-Key` (or `request_id` in the body, or per-item `request_id` in a
batch) makes an async retry return the same receipt. The key is scoped to the
owner and hashed against the normalized payload: the same key with a different
payload is `409`. A batch-level `Idempotency-Key` is expanded to a stable
per-item key derived from the header and index. The synchronous path is still
append-only.

The worker runs by default under `atwintology serve`; start a separate one with
`atwintology worker`, or use `serve --no-worker` and a supervised worker. A
transient provider or storage failure retries with exponential backoff up to five
attempts; terminal errors retain their error object. `atwintology worker
--retry-errors` requeues terminal errors.

For an agent write, include `author_kind: "agent"` and `model: "<model-id>"` (or
use an agent credential, which fixes both). The service creates the model lane
on the first write.

Batch form: send `{"observations": [ ... ]}`. Up to 100 items are processed;
the response is `200` with one result per index, including per-item errors. With
`"async": true` the response is `202` and each result carries its receipt; the
batch-level key is derived per item when no item key is supplied. A synchronous
batch is not a transaction across items — successful items commit.

If definition extraction is requested and no chat model is configured, the
observation is still stored, the response says `degraded: true`, and a warning
is recorded in its metadata. The same is true if the model endpoint fails. An
unavailable **embedding** backend is a hard failure and nothing is stored.

### `POST /handoff`

Store a complete continuation checkpoint for the next agent:

```json
{
  "owner": "alex",
  "state": {
    "task": "finish the taxonomy",
    "done": ["dolphin", "whale"],
    "next": ["seal"],
    "open_questions": ["is seal a mammal?"]
  },
  "note": "ready for the next agent",
  "client_id": "my-client"
}
```

`state` must be a finite JSON object. It is stored whole or refused with `413`
above 65,536 bytes; it is never truncated. The response has `handoff_id`,
`state_digest`, `state_bytes`, `cursor_seq` and `created_at`. A `handoff.created`
event is written to the language feed. An agent write must have a current sync
cursor; a human or master write does not. `GET /resume` reads the latest handoff
and the post-handoff delta.

### Taxonomy endpoints

- `POST /taxonomy/classes` with `owner`, `name`, optional `parent` (id or name)
  and `description` creates a class.
- `POST /taxonomy/classes/delete` with `owner`, `class_id` deletes it; children
  become roots and assignments are removed.
- `POST /taxonomy/assign` with `owner`, `class` (id or name), optional `term`,
  `sense_id`, `scope`, `model`, `source` and `confidence` assigns a sense to a
  class.
- `POST /taxonomy/unassign` with `owner`, `sense_id` and `class` removes one
  assignment.

A sense can belong to more than one class. Classes are owner-scoped and shared
across lanes; a human credential cannot classify an agent-lane sense and an
agent credential cannot classify another lane. Agent writes require the sync
cursor and emit a `taxonomy.assigned`/`taxonomy.unassigned` or
`taxonomy.class.created` event. The taxonomy works without the semantic extra.

### `POST /define`

```json
{
  "owner": "alex",
  "scope": "human",
  "term": "trace",
  "definition": "the recorded path of a run, with timestamps",
  "source": "manual",
  "confidence": 0.9,
  "mode": "update",
  "observed_at": "2026-12-22T09:00:00Z",
  "sense_id": 14
}
```

`mode` is:

- `auto` (default) — compare with current senses and choose by vector similarity;
  this can create a new sense.
- `update` — grow the current sense, or the explicit `sense_id`.
- `new` — deliberately create a separate sense.

The UI uses `update` for "save meaning" and offers a separate-sense checkbox.
`source` is `manual`, `agent`, or `import`. The response includes `sense_id` and
`changed`. Repeating the exact current definition with identical provenance is a
no-op in history; a changed confidence, source, model, or note appends a
revision even when the definition text is the same.

A definition write does not approve itself. In current mode (the default) the
new revision is effective immediately, and approval is an optional pinned
baseline; in steward mode an unapproved meaning remains a `proposal`. Approval is
a separate `POST /approve` that names a sense and an exact revision; the write
path does not run the reasoner. Existing human definitions migrated from schema
v4 were grandfathered with the `migration` steward. An agent credential cannot
approve, and a failed approval returns `422 validation_failed` with the report
under `error.validation` and no change to the pointer or log. Approval requires
the semantic layer because it records a validation receipt.

### `POST /approve`

```json
{
  "owner": "alex",
  "sense_id": 2,
  "revision_id": 2,
  "note": "the narrower meaning is the governed one"
}
```

`revision_id` is optional; when omitted the current revision is approved. An
older `revision_id` is the rollback path. Add `"withdraw": true` (and omit
`revision_id`) to clear the approved pointer; the decision log keeps both
events. An agent credential is refused with `403`; a human credential may act
for its own owner; the master may act for any owner.

```json
{
  "approved": true,
  "sense_id": 2,
  "revision_id": 2,
  "decision": "approve",
  "approval_id": 3,
  "approver": "human:cred_...",
  "validation": {
    "conforms": true,
    "digest": "…",
    "triples": 569
  }
}
```

The full validation report is returned on success. A `withdraw` returns
`withdrawn: true` and the previous revision id. Approving the same revision twice
is idempotent and adds no new approval row. Failure of the SHACL/OWL/dangling
check is `422 validation_failed`, with the report in `error.validation`; no
approval row or pointer change is committed. Approval is available in both
governance modes; current mode does not require it, and steward mode uses the
latest approved revision as the effective meaning.

### `POST /ontology/sparql`

```json
{
  "owner": "alex",
  "query": "SELECT ?sense ?definition WHERE { ?sense a atw:Sense ; skos:definition ?definition }",
  "limit": 200,
  "infer": true
}
```

Only SELECT and ASK are accepted. `limit` is 1–1,000 (default 200); `infer`
defaults to true. Prefixes `atw`, `skos`, `rdf`, `rdfs`, `owl`, `xsd`, `schema`
and `prov` are pre-bound. The response contains `columns`, `rows`,
`row_count`, `truncated`, `inferred`, `inferred_triples`, `warnings`,
`contradictions`, `digest` and `tbox_digest`. Queries that use `SERVICE`,
`FROM`, `REGEX`, `REPLACE`, unbounded property paths, SPARQL Update or
CONSTRUCT/DESCRIBE are refused with `400`. The query runs in a separate
read-only process with a 30-second timeout; timeout is `504 query_timeout`.
See [docs/LIMITS.md](docs/LIMITS.md) for the character, line and pattern bounds.

### `POST /translate`

```json
{
  "text": "Use gabagoo with the backlog.",
  "source_owner": "alex",
  "target_owner": "sam",
  "source_scope": "human",
  "target_scope": "human",
  "source_model": null,
  "target_model": null
}
```

The response contains `output`, `concepts`, `mappings` (source, target, score,
kind), `unmapped`, and a `reason` when the target is empty. Input is limited to
4,000 characters. The longest matching source term span wins. An exact target
term is preserved only when its sense is compatible; otherwise the nearest
qualified target term is chosen. A score below the threshold preserves the
source word.

### `POST /clarifications/{id}`

```json
{"resolution": "different", "note": "roaming means a deliberate route"}
```

`resolution` is `same`, `different`, or `dismiss`. The result becomes an
`equivalent` or `contrast` relation with the note; `dismiss` records no
relation. In current mode an agent credential may answer `same` or `dismiss`
only when the stored definition similarity is at or above
`ATWINTOLOGY_CLARIFY_AGENT_MIN` (default 0.97) and the write has a current sync
cursor; `different` and all steward-mode resolutions are human-only. An
`equivalent` relation is a positive translation relation for that pair; a
`contrast` relation blocks the pair even when vectors are close. A pair is not
re-asked while both senses keep their current revisions; a later revision
reopens the question. Current-mode open items older than
`ATWINTOLOGY_CLARIFY_AUTO_EXPIRE_DAYS` (default 14, 0 disables) are
auto-dismissed on the next queue or resume read and emit `clarification.dismissed`.

### `POST /lead`

Set or clear the owner's lead agent lane for term contention:

```json
{"owner": "alex", "model": "architect-model"}
```

Use `{"owner": "alex", "model": ""}` or omit `model` to clear. A lead lane can
write a contended term during its cooldown; a human write also clears the
cooldown. Only open mode, a master token, or the owner's human credential may
set the lead lane. `GET /lead?owner=` returns the value.

### `POST /credentials`

Master or open mode only.

```json
{"owner": "alex", "kind": "agent", "model": "atlas-4b", "label": "research"}
```

The response contains the token once. Only its SHA-256 hash is stored. Agent
credentials require a model. A human credential is scoped to one owner and can
write only the human lane.

### `DELETE /credentials/{id}`

Master or open mode only. Revocation is permanent for that token. The response is
`{"revoked": "<id>"}`.

### `POST /owners` and `POST /demo`

Master or open mode only.

```json
{"owner": "alex", "label": "Alex"}
```

`POST /demo` takes `{"owner": "demo", "reset": false}` and seeds the labelled
synthetic ledger. Reset refuses to erase an owner that was not created by the
demo seed.

### The agent language mesh

Agent credentials that write `ingest`, `define`, or `language/act` pass a sync
gate by default. Send `X-Atwin-Agent-Id: <agent-id>` on every agent write and a
read, ack, write loop:

```
GET  /api/v1/language/updates?owner=alex&client=agent-1
POST /api/v1/language/ack  {"owner":"alex","client_id":"agent-1","cursor":42}
POST /api/v1/ingest ...    (with X-Atwin-Agent-Id: agent-1)
```

`/language/updates` returns `events` (the delta), `cursor` (last returned event),
`latest_cursor`, `has_more`, `min_cursor`, `resync_required`, and `since`. The
events are `sense.created`, `sense.revised`, `clarification.opened`,
`clarification.resolved`, `clarification.dismissed`, `relation.created`, and
`act.<propose|challenge|confirm|defer|clarify>`. The default page is 100 events,
maximum 500. A per-owner event carries its lane, actor, term/sense ids and the
new definition or act payload.

`/language/ack` records the last consumed cursor for that credential and client.
The stored cursor only advances. A missing cursor with existing events, or a lag
above `ATWINTOLOGY_AGENT_MAX_LAG` (default 64), makes an agent write return
`409 language_sync_required` with `cursor`, `latest_cursor`, `max_lag`, and
`client_id`. Sync, acknowledge, and retry once. `ATWINTOLOGY_AGENT_SYNC=off`
disables the gate.

`POST /api/v1/language/act` sends a typed, grounded act:

```json
{
  "owner": "alex",
  "term": "trace",
  "sense_id": 7,
  "act": "challenge",
  "to": {"model": "atlas-4b", "client_id": "atlas-1"},
  "text": "Which trace do you mean?",
  "reply_to": "lact_...",
  "request_id": "turn-9-act-1"
}
```

The act must name an existing term in the owner's lexicons; use `ingest` or
`define` first for a new meaning. The response is `201` with `id`, `event_seq`,
`cursor`, `deduplicated`, and `act`. The `request_id` or `Idempotency-Key` makes
a retry return the same act. Omit `to` to address the owner's agent set.

`POST /api/v1/language/prune` (master or open mode) keeps the newest `keep`
events (default 10,000) and records a floor. An older cursor then gets
`resync_required: true`; the agent must read current meanings and acknowledge
`latest_cursor`. See [LANGUAGE_MESH.md](LANGUAGE_MESH.md) for the protocol and
scale argument.

## Errors

Errors use fixed labels and a fixed shape:

```json
{"error": {"code": "invalid_request", "message": "text is empty", "hint": "Check the request field and try again."}}
```

Common codes and HTTP statuses:

| Code | Status | Meaning |
| --- | --- | --- |
| `invalid_request` | 400 | a field, type, or bound is wrong |
| `unauthorized` | 401 | a token is required or invalid |
| `forbidden` | 403 | the principal's lane/owner does not own this operation |
| `not_found` | 404 | no such route, term, sense, or credential |
| `conflict` | 409 | a conflicting write |
| `language_sync_required` | 409 | an agent write is behind the language feed; sync and acknowledge first |
| `term_contention` | 409 | repeated agent revisions or challenges on one term; retry after the cooldown or use the lead/human break |
| `payload_too_large` | 413 | request body exceeds the cap |
| `uri_too_long` | 414 | the request URI exceeds the server limit |
| `validation_failed` | 422 | the SHACL/OWL check did not conform; `error.validation` carries the report |
| `model_output_invalid` | 502 | the chat model did not return the required JSON |
| `provider_unavailable` | 503 | the configured model endpoint is unavailable |
| `busy` | 503 | the bounded semantic slot or another service semaphore is busy; retry shortly |
| `storage_busy` | 503 | another process is writing; retry the same request once |
| `query_timeout` | 504 | the SPARQL worker exceeded its 30-second bound |
| `configuration_error` | 500 | embedding space or configuration is inconsistent |
| `semantic_error` | 500 | the semantic graph could not be built or queried; run doctor |
| `semantic_unavailable` | 503 | the optional semantic extra is absent or disabled; install `atwintology[semantics]` and check `ATWINTOLOGY_SEMANTICS` |

A `term_contention` error also carries `term`, `retry_after_seconds`,
`locked_until` and the optional `lead_model`. A `language_sync_required` error
carries `cursor`, `latest_cursor`, `max_lag` and `client_id`. Remote model error
text is not copied into the API error. The model output is validated against the
requested JSON shape before it is used.

## Bounds and transport rules

- Request body: 2 MB by default (`ATWINTOLOGY_MAX_BODY`, 16 KB–16 MB).
- Batch: 100 observations. Definitions: 64 per observation. Distinct terms: 512
  per observation.
- Text: 20,000 characters by default; definitions 1,000; notes 500.
- Queue: one durable inbox row per async item. A request key is scoped to one
  owner; the same key with a different normalized payload is `409`.
- Language feed: page 1–500, default 100. Act text 500 characters; act/sense and
  client ids bounded. Agent lag default 64 semantic events; `since` is a
  non-negative sequence, never ahead of the latest event for an ack.
- Semantic reads: SPARQL is 16,000 characters measured before trimming, 400
  lines, 64 triple patterns and 1–1,000 rows (default 200), with a 30-second
  worker timeout. The service allows two concurrent semantic operations and
  waits 10 seconds for a slot before `503 busy`. Approval notes are 500
  characters. `sense_id`/`revision_id` are positive integers.
- Credential labels: 80 characters; owner ids: 64 characters.
- A malformed `Content-Type`, malformed JSON, or a missing `Content-Length` for
  a body is rejected before the service is called.
- Request `Host` must match the configured bind host (or `localhost`); an
  unexpected `Host` is `403`.
- `Origin` on a browser write must match the service origin or
  `ATWINTOLOGY_ALLOWED_ORIGINS`. Requests without `Origin` are CLI/agent calls.
- CORS preflights allow `Authorization`, `Content-Type`, `Idempotency-Key`, and
  `X-Atwin-Agent-Id`.
- Static UI responses carry a deny-by-default CSP, `nosniff`, no-referrer, and
  frame denial. The UI never uses `innerHTML` for user text.

The exact route list is the `_get`, `_post`, and `_delete` methods in
`src/atwintology/api.py`. There is no versioning layer beyond `/api/v1`.

## Examples

```sh
TOKEN="$(atwintology token create --owner alex --model atlas-4b --json | python -c 'import json,sys; print(json.load(sys.stdin)["token"])')"

curl -s http://127.0.0.1:8755/api/v1/ingest \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"owner":"alex","text":"The trace is the path of a run.","author_kind":"agent","role":"assistant"}'
```

```sh
curl -s 'http://127.0.0.1:8755/api/v1/terms?owner=alex&scope=collated&q=recorded%20path'
```
