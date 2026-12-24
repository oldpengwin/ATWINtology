# MCP attachment

ATWINtology ships a **read-only stdio MCP server** for agents that need the
owner's lexicon and language grammar without taking a write path.

It is a thin adapter over the same engine as the CLI and HTTP API:

```text
MCP client
    |  stdio (JSON-RPC, stdout)
    v
atwintology.mcp.server
    |  authenticate on every call; bind one owner; no domain rules
    v
LexiconService + RetrievalService
    |
    v
SQLite WAL (one local file)
```

The server is built on the official MCP Python SDK v2 (`MCPServer`; the
`FastMCP` class in SDK v1 was renamed). It adds only the optional `mcp` extra:
the core package still requires only `numpy`.

## What it is not

- **Not a write path.** There are no MCP tools for ingest, define, record, or
  act. The HTTP API and the Cordis host adapter
  ([AGENT_INTEGRATION.md](AGENT_INTEGRATION.md)) remain the only write paths.
- **Not enforcement.** MCP tools are model-controlled. They cannot see the
  transcript, force a recall, or prove a write. The host adapter's pre-turn
  context injection and the HTTP `409` gate remain the enforcement points.
- **Not a sentence grammar checker.** This repository has no independent
  `GrammarChecker`; its grammar is the language-mesh act protocol. The
  `atwin_validate` tool validates that grammar read-only (see below).
- **Not a privilege drop.** The stdio process runs with the OS account's
  access to the local database. The owner binding and token checks govern the
  MCP surface, not the file permissions. Do not run this server with a master
  token on behalf of an untrusted process.

## Run it

The core quickstart uses the project environment; the MCP server needs the
optional extra:

```sh
uv sync --extra mcp
uv run --extra mcp atwintology-mcp --owner alice
```

The process reads the same `ATWINTOLOGY_HOME` / `ATWINTOLOGY_DB` as the API.
`--home` selects a different home explicitly. `--scope` defaults to `human`;
`--model` supplies the default model for `agent` or `collated` views.

An MCP client configuration looks like:

```json
{
  "mcpServers": {
    "atwintology": {
      "command": "uv",
      "args": [
        "--directory",
        "C:\\Users\\you\\Documents\\ATWINtology",
        "run",
        "--extra",
        "mcp",
        "atwintology-mcp",
        "--owner",
        "alice"
      ],
      "env": {
        "ATWINTOLOGY_MCP_TOKEN": "<master token or scoped agent credential>"
      }
    }
  }
}
```

`uv --directory` is a global option; `--owner` is required. The token belongs
in the environment, not in `args` (process arguments are visible to other local
processes).

## Authentication and owner binding

The server binds exactly one owner and one default lane at startup. There is no
`owner` parameter on any tool. A model cannot point the server at another
owner's lexicon.

| Environment | Behaviour |
| --- | --- |
| `ATWINTOLOGY_TOKEN` unset, `ATWINTOLOGY_MCP_TOKEN` unset | Local open mode. This is the same mode as an unauthenticated loopback API: the bound owner is available to the local process. |
| `ATWINTOLOGY_TOKEN` set, `ATWINTOLOGY_MCP_TOKEN` unset | Startup fails. The MCP process does not fall back to the HTTP master token. |
| `ATWINTOLOGY_MCP_TOKEN` set | The token is authenticated on **every** tool call. It may be the master token or a scoped agent/human credential. If the credential belongs to another owner, the call is refused. |
| Agent credential | Reads are limited by the same owner and lane rules as HTTP. The credential's `owner_id`, `kind`, and `model` are the principal; no tool can claim another actor lane. |

The MCP re-authenticates per call, matching the HTTP API. Revoking a credential
makes subsequent MCP calls fail even if the stdio process is still alive. The
`authenticate` call updates the credential's `last_used_at` (the same best-effort
bookkeeping the HTTP path performs); that is authentication bookkeeping, not a
lexicon write.

The lookup, search, suggest and stats tools accept optional `scope` / `model`
values for the read view. They are validated through the same
`LexiconService.resolve_view` / owner checks used by `GET /api/v1/terms` and
`GET /api/v1/term`. The default values are fixed at startup. The semantic tools
(`atwin_describe`, `atwin_validate_ontology`, `atwin_sparql`) are owner-wide and
take no lane; they read the same owner's materialized graph as the HTTP semantic
endpoints.

## Tools

All eight tools are advertised with the MCP `readOnlyHint`, `destructiveHint:
false`, `idempotentHint: true`, and `openWorldHint: false` annotations.

| Tool | Input | Result |
| --- | --- | --- |
| `atwin_lookup` | `term`, optional `scope`/`model` | Exact term detail from `RetrievalService.detail`. An absent term returns `found: false` rather than an MCP error. |
| `atwin_search` | `query`, optional `scope`/`model`, `limit` 1–200, `offset` 0–100,000 | Hybrid ranked search (exact + FTS5 + vector RRF). Each item carries its `score`. Same ranking and page bounds as `GET /api/v1/terms?q=`. |
| `atwin_suggest` | `query`, optional `scope`/`model`, `limit` 1–20 | A short ranked search, not a prefix-only trie. Exact lookup is folded into the ranking; the evidence shape matches `atwin_search`. |
| `atwin_stats` | optional `scope`/`model` | The selected view's overview/counts plus the bound owner's language-feed status. Never global or cross-owner totals. |
| `atwin_validate` | `act`, `term`, optional `sense_id`, `text`, `to`, `reply_to`, `request_key`, `client_id` | A read-only language-mesh grammar check (below). |
| `atwin_describe` | none | The owner's T-Box classes, reused vocabularies, properties, SHACL rules, mapping file and digests. | |
| `atwin_validate_ontology` | none | SHACL + OWL-RL report over the owner's materialized graph: `conforms`, results, inferred `owl:sameAs`, contradictions, dangling references and digest. | |
| `atwin_sparql` | `query`, optional `limit` 1–1,000, optional `infer` | A bounded, read-only SELECT/ASK result with rows, truncation flag, inferred triples, warnings and digest. | |

### `atwin_describe`, `atwin_validate_ontology` and `atwin_sparql`

These expose the semantic layer described in [ONTOLOGY.md](ONTOLOGY.md). They do
not write, and they are bound to the session owner. `atwin_validate_ontology`
runs SHACL and OWL-RL over the materialized graph and returns the same report as
`GET /api/v1/ontology/validate`; OWL `owl:sameAs` inferences are warnings, not
merges. `atwin_sparql` accepts only SELECT or ASK and refuses SPARQL Update,
`SERVICE`, `FROM`, `REGEX`, `REPLACE` and unbounded property paths. It runs the
same separate read-only worker as the HTTP endpoint, with the 30-second,
1,000-row, 16,000-character, 400-line and 64-pattern bounds. `limit` defaults to
200; `infer` defaults to true. A query that hits the row limit returns the rows
with `truncated: true`.

An agent credential can call these tools for its own owner and is refused for
another owner. Because they are owner-wide, they see the same owner's human and
agent lanes that a collated read sees. The human-only approval action is not an
MCP tool; approvals and withdrawals remain on the HTTP API, CLI and UI.

### `atwin_validate`: read-only language grammar

The language mesh is ATWINtology's grammar: typed acts (`propose`, `challenge`,
`confirm`, `defer`, `clarify`) grounded in a term/sense, addressed to an owner
and lane, with a strict agent sync cursor. `atwin_validate` runs that exact
grammar through a private no-write mode of `language_act`; it does not call a
second implementation.

It checks, in the same order as the HTTP act path:

1. owner and principal access;
2. act kind and term normalization;
3. note, `request_key`, `reply_to`, `to.owner`, `to.model`, `to.client_id`
   bounds and the same-owner addressing rule;
4. sense id;
5. the strict agent sync gate (`language_sync_required`, with cursor, latest
   cursor, max lag, and client);
6. term/sense resolution, the actor lane, and `reply_to` existence;
7. idempotent `request_key` deduplication.

A valid result:

```json
{
  "valid": true,
  "read_only": true,
  "deduplicated": false,
  "issues": [],
  "owner": "alice",
  "actor": {"kind": "agent", "model": "atlas-4b", "credential_id": "cred_…"},
  "current_cursor": 414,
  "resolved": {
    "act": "challenge",
    "term": "safe",
    "term_id": 12,
    "sense_id": 7,
    "to": {"owner": "alice", "model": "other-4b", "client_id": null},
    "from_lexicon_id": "agent:alice:atlas-4b",
    "reply_to": null,
    "request_key": null
  },
  "existing_act": null
}
```

An invalid result has `valid: false` and one issue:

```json
{
  "valid": false,
  "read_only": true,
  "deduplicated": false,
  "issues": [
    {
      "code": "language_sync_required",
      "message": "This agent is behind the shared language feed; sync before writing",
      "hint": "Call GET /api/v1/language/updates for your agent id, acknowledge the returned cursor, then retry the write.",
      "cursor": 0,
      "latest_cursor": 414,
      "max_lag": 64,
      "client_id": "a-1"
    }
  ],
  "owner": "alice",
  "actor": {"kind": "agent", "model": "atlas-4b", "credential_id": "cred_…"},
  "current_cursor": 414,
  "resolved": null,
  "existing_act": null
}
```

Important properties:

- It emits **no** `language_events`, **no** `language_acts`, and does not call
  `bump_epoch`.
- It does **not** create the actor's agent lexicon when that lane does not exist.
  The real HTTP act path may create it inside its transaction; the validator
  reports the resolved lane without doing so.
- It does **not** reserve an act id, request key, or cursor. The result is
  advisory. A valid result can still become stale or invalid before the host's
  HTTP act; the HTTP path rechecks inside its write transaction and remains the
  authority.
- A syntactically valid retry with an existing `request_key` returns
  `deduplicated: true` and the existing act, matching the HTTP idempotent
  return.
- The sync gate is not bypassed by the validator. To act, the agent still
  acknowledges its cursor through `GET /api/v1/language/updates` and
  `POST /api/v1/language/ack`; then the host writes through the HTTP API or the
  host adapter.

## Contract conformance

The MCP tool surface is checked as a contract, not only exercised by happy-path
calls:

- `tests/test_mcp.py` compares `MCPServer.list_tools()` for every tool with a
  golden JSON schema and asserts that the advertised set contains no ingest,
  define, record, act, credential, or token tool.
- `tests/test_mcp_stdio.py` starts the real child and asserts that its
  `initialize`/`list_tools` result matches the same golden after transport
  serialization.
- `tests/test_mcp_parity.py` sends the hostile lookup/search inputs and page
  bounds through both the HTTP client and the MCP tool path and requires the
  same refusal/acceptance outcome; `atwin_validate` note controls are refused by
  HTTP and returned as a structured `invalid_request` issue by the read-only
  validator.
- Control characters are refused at the shared service boundaries:
  `normalize_term`, `RetrievalService.search`, and `_clean_note`. The adapter's
  Pydantic bounds are `limit` 1–200, `offset` 0–100,000, `query` ≤ 500
  characters, and the service's term normalization limit is 80 characters.

The supported SDK lines render optional Pydantic fields differently: MCP 2.3.x
uses `anyOf`/`default: null` for them, while 2.4.x emits the direct form. The
tool names, bounds, annotations, and semantics are identical. Each line therefore
has its own exact golden (`tests/golden/mcp_tools-2.3.json` and
`tests/golden/mcp_tools-2.4.json`), selected from the installed `mcp` version;
the comparison is not relaxed.

## Errors

Domain failures at the MCP tool boundary are mapped to fixed, safe messages of
the form `code: message — hint` and become MCP tool errors. Unexpected
exceptions are left to the SDK, which reports a generic tool error and logs the
detail server-side; the client does not receive a Python traceback. Grammar
issues from `atwin_validate` are normal structured results, not MCP errors.

The stdio protocol owns stdout; the server logs to stderr with the
`ATWINTOLOGY_MCP_LOG` level (default `WARNING`). The token is never logged and is
not passed on the command line.

## Trust boundary summary

- **Bound owner:** one owner per process; no tool can override it.
- **Bound default lane:** `--scope`/`--model`; a tool may request another lane
  within the owner, validated by the shared view resolver.
- **Principal:** from the environment token, re-authenticated per call, with the
  credential's lane and owner. Revocation is immediate on the next call.
- **No writes:** no ingest/define/act/record tools; `atwin_validate` is a no-write
  path and the semantic tools only describe, validate, export-query or boundedly
  query one owner's graph. The HTTP API and host adapter remain the write and
  enforcement boundary; approval is not exposed as an MCP action.
- **Tool control:** the model decides whether to call these tools; it cannot be
  forced to recall or act. They are advisory evidence, not proof of model intent.
- **Local process trust:** the owner binding is not a container or OS sandbox.
  The process has direct SQLite access with the local account's permissions.
- **Read lanes:** an agent credential can read its owner's human lane, as on
  HTTP. Write separation is not read secrecy within one owner
  ([SECURITY.md](SECURITY.md)).
- **Transport:** stdio only. No Streamable HTTP or SSE listener is started.

## Tests

The tests live outside the package:

```sh
uv sync --extra mcp --extra dev
uv run --extra mcp --extra dev pytest tests/test_mcp.py \
  tests/test_mcp_stdio.py tests/test_mcp_parity.py -q
```

`tests/test_mcp.py` covers the eight tool surfaces, owner binding, per-call
authentication, revocation, read-lane parity with HTTP, structured grammar
issues, the read-only validator (no act/event/lexicon writes), the semantic
describe/validate/SPARQL tools and their unsafe-query refusal, idempotent
deduplication, the golden tool contract, and the HTTP act parity for valid and
invalid acts. `tests/test_mcp_stdio.py` starts the real
`python -m atwintology.mcp` child and performs the MCP initialize/list/call
handshake over stdio, comparing the post-transport tool schemas with the golden.
`tests/test_mcp_parity.py` holds the hostile-input and page-bound parity cases.
The HTTP parser regressions found by the Atheris API harness are pinned in
`tests/test_api_parser.py`.

The deeper contract is in [SECURITY.md](SECURITY.md),
[AGENT_INTEGRATION.md](AGENT_INTEGRATION.md), and
[LANGUAGE_MESH.md](LANGUAGE_MESH.md).
