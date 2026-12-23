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
demo, or resolve a human distinction. A contradictory `owner`, `model`, or
`author_kind` is rejected with `403`, not silently replaced. The master token
can cross owner boundaries.

`GET /api/v1/health` is the only endpoint that is always public. It reports
whether auth is required, but never returns a token or a path.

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

## Read endpoints

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/health` | name, version, and auth flag |
| GET | `/me` | the caller's principal and auth state |
| GET | `/status` | counts, model status; non-master callers get their owner only |
| GET | `/owners` | owners visible to the caller |
| GET | `/lexicons?owner=` | lexicons and weights for an owner |
| GET | `/overview?owner=&scope=&model=` | counts, movers, recent evidence, clarifications, grid summary |
| GET | `/terms?owner=&scope=&model=&q=&sort=&limit=&offset=` | a page of terms; `q` switches to hybrid search |
| GET | `/term?owner=&scope=&model=&term=` | one term: senses, revisions, evidence, timestamp token, dense 30-day timeline, pragmatics, stem/forms, lanes, entropy |
| GET | `/observations?owner=&scope=&model=&limit=` | recent observations (max 100) |
| GET | `/grid?owner=&scope=&model=` | current plate: dimensions, capacity, empty cells, nodes |
| GET | `/clarifications?owner=&status=&limit=` | the distinction queue (`open`, `resolved`, `dismissed`) |
| GET | `/credentials?owner=` | credential metadata, never a token; a scoped credential sees only itself |

`sort` is `usage`, `recent`, or `alpha`. `limit` is 1–200 for term pages;
`offset` is 0–100,000. A search query is capped at 500 characters. The search
fuses FTS5 lexical hits with vector hits using reciprocal-rank fusion, returning
the best sense per term.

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
definitions may be attached. Up to
20,000 characters of text are accepted by default; it is configurable with
`ATWINTOLOGY_MAX_TEXT`.

For an agent write, include `author_kind: "agent"` and `model: "<model-id>"` (or
use an agent credential, which fixes both). The service creates the model lane
on the first write.

Batch form: send `{"observations": [ ... ]}`. Up to 100 items are processed;
the response is `200` with one result per index, including per-item errors. A
batch is not a transaction across items — successful items commit.

If definition extraction is requested and no chat model is configured, the
observation is still stored, the response says `degraded: true`, and a warning
is recorded in its metadata. The same is true if the model endpoint fails. An
unavailable **embedding** backend is a hard failure and nothing is stored.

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
`changed`. Repeating the exact current definition is a no-op in history.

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
relation. An agent credential is refused.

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
| `payload_too_large` | 413 | request body exceeds the cap |
| `uri_too_long` | 414 | the request URI exceeds the server limit |
| `model_output_invalid` | 502 | the chat model did not return the required JSON |
| `provider_unavailable` | 503 | the configured model endpoint is unavailable |
| `storage_busy` | 503 | another process is writing; retry the same request once |
| `configuration_error` | 500 | embedding space or configuration is inconsistent |

Remote model error text is not copied into the API error. The model output is
validated against the requested JSON shape before it is used.

## Bounds and transport rules

- Request body: 2 MB by default (`ATWINTOLOGY_MAX_BODY`, 16 KB–16 MB).
- Batch: 100 observations. Definitions: 64 per observation.
- Text: 20,000 characters by default; definitions 1,000; notes 500.
- Credential labels: 80 characters; owner ids: 64 characters.
- A malformed `Content-Type`, malformed JSON, or a missing `Content-Length` for
  a body is rejected before the service is called.
- Request `Host` must match the configured bind host (or `localhost`); an
  unexpected `Host` is `403`.
- `Origin` on a browser write must match the service origin or
  `ATWINTOLOGY_ALLOWED_ORIGINS`. Requests without `Origin` are CLI/agent calls.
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
