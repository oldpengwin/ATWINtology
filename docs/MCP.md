# MCP attachment

ATWINtology ships a **stdio MCP server** that standard clients can attach to
without running a separate ATWINtology HTTP service. It is read-only by default;
`--write --scope agent --model <model>` exposes the agent-lane write tools.

It is a thin adapter over the same engine as the CLI and HTTP API:

```text
MCP client
    |  stdio (JSON-RPC, stdout)
    v
atwintology.mcp.server
    |  authenticate on every call; bind one owner; no domain rules
    v
LexiconService + RetrievalService + TaxonomyService
    |
    v
SQLite WAL (one local file)
```

The server is built on the MCP Python SDK v2 (`MCPServer`). It needs the optional
`mcp` extra. The semantic tools are registered only when the optional semantics
extra is installed and enabled; the core server, handoff and taxonomy work
without RDFLib, OWL-RL or pyshacl.

## What it is not

- **Not the enforcement point.** MCP tools are model-controlled. They cannot see
  the transcript, force a recall, or prove a write. The service still enforces
  lanes, ownership, credential revocation and the sync cursor inside the call.
- **Not a sentence grammar checker.** Its grammar is the language-mesh act
  protocol. `atwin_validate` validates that grammar read-only.
- **Not a privilege drop.** The stdio process runs with the OS account's access
  to the local database. The owner binding and token checks govern the MCP
  surface, not file permissions. Do not run the server with a master token on
  behalf of an untrusted process.
- **Not a second store.** MCP, CLI, UI and HTTP all use the same SQLite file.

## Run it

Install the skill, create the token and patch the detected clients in one
command:

```sh
atwintology install --owner alice --model claude-sonnet
```

It wires the agent's own lane for read, define and act by default; pass
`--read-only` to keep it read-only. The manual launch commands are:

```sh
uv sync --extra mcp --extra semantics --extra dev
atwintology token create --owner alice --kind agent --model claude-sonnet \
  --label "Claude Code"
ATWINTOLOGY_MCP_TOKEN=<agent-token> atwintology-mcp --owner alice \
  --scope agent --model claude-sonnet --write --client-id claude-code \
  --detect-workspace
```

The read-only default is:

```sh
ATWINTOLOGY_MCP_TOKEN=<reader-token> atwintology-mcp --owner alice \
  --scope collated
```

The process reads the same `ATWINTOLOGY_HOME` / `ATWINTOLOGY_DB` as the API.
`--home` selects a different home explicitly. `--scope` defaults to `human`.
`ATWINTOLOGY_DB` is a single explicit store and cannot be combined with a
non-main workspace (including `--detect-workspace` on a feature branch); use the
home-based workspace model for branches.
`--write` requires `--scope agent` and a stable `--client-id`; the client id is
part of the sync cursor key. The write tools are not exposed without `--write`.

An MCP client configuration with an agent credential:

```json
{
  "mcpServers": {
    "atwintology": {
      "command": "atwintology-mcp",
      "args": [
        "--owner", "alice",
        "--scope", "agent",
        "--model", "claude-sonnet",
        "--write",
        "--client-id", "claude-code",
        "--detect-workspace"
      ],
      "env": {
        "ATWINTOLOGY_MCP_TOKEN": "<agent token for the claude-sonnet lane>"
      }
    }
  }
}
```

The token belongs in the environment, not in `args` (process arguments are
visible to other local processes). The auto-generated client configs are in
[integrations/claude-code](../integrations/claude-code/README.md),
[integrations/cursor](../integrations/cursor/README.md) and
[integrations/generic-mcp](../integrations/generic-mcp/README.md). A
`SessionStart` hook runs `atwintology resume --context`; `UserPromptSubmit` and
`PreToolUse` run `atwintology-hook-delta`, which emits
`hookSpecificOutput.additionalContext` for lightweight mid-session deltas;
`Stop` can run `atwintology-hook-harvest` for opt-in automatic extraction. See
[integrations/claude-code](../integrations/claude-code/README.md). `atwin_resume`
remains the native in-session path. The delta hook does not acknowledge the MCP
cursor, so the write gate still requires `atwin_sync`.

`--workspace <name>` selects a branch-scoped store; `--detect-workspace` derives
the name from the current git branch. A new workspace is seeded from main on
first use; branch definitions do not touch main until
`atwintology workspace merge --from <branch> --owner <owner>`. The merge is
definition-level, session-scoped, and reports skipped conflicts.

## Authentication and owner binding

The server binds exactly one owner and one default lane at startup. There is no
`owner` parameter on any tool. A model cannot point the server at another
owner's lexicon.

| Environment | Behaviour |
| --- | --- |
| `ATWINTOLOGY_TOKEN` unset, `ATWINTOLOGY_MCP_TOKEN` unset | Local open mode. This is the same mode as an unauthenticated loopback API: the bound owner is available to the local process. |
| `ATWINTOLOGY_TOKEN` set, `ATWINTOLOGY_MCP_TOKEN` unset | Startup fails. The MCP process does not fall back to the HTTP master token. |
| `ATWINTOLOGY_MCP_TOKEN` set | The token is authenticated on **every** tool call. It may be the master token or a scoped agent/human credential. If the credential belongs to another owner, the call is refused. |
| Agent credential | The credential's `owner_id`, `kind`, and `model` are the principal; no tool can claim another actor lane. Read tools can read the owner's lanes; write tools write only the credential's agent lane. |
| Human credential | Read tools work. In write mode, `--scope agent` is required; a human credential cannot write an agent lane and startup refuses. |
| Master token | Administrative. In write mode it can write an agent lane when `--model` names it; prefer a per-model agent credential for normal clients. |

Revoking a credential makes subsequent MCP calls fail even if the stdio process
is still alive. The `authenticate` call updates the credential's `last_used_at`
as best-effort bookkeeping; that is not a lexicon write.

The lookup, search, suggest and stats tools accept optional `scope` / `model`
values for the read view. They are validated through the same
`LexiconService.resolve_view` / owner checks used by `GET /api/v1/terms` and
`GET /api/v1/term`. The default values are fixed at startup. The semantic tools
are owner-wide and take no lane.

## Read tools

All read tools are advertised with `readOnlyHint: true`, `destructiveHint:
false`, `idempotentHint: true`, and `openWorldHint: false`.

| Tool | Input | Result |
| --- | --- | --- |
| `atwin_lookup` | `term`, optional `scope`/`model` | Exact term detail. An absent term returns `found: false` rather than an MCP error. |
| `atwin_search` | `query`, optional `scope`/`model`, `limit` 1–200, `offset` 0–100,000 | Hybrid ranked search (exact + FTS5 + vector RRF). Each item carries its score. |
| `atwin_suggest` | `query`, optional `scope`/`model`, `limit` 1–20 | A short ranked search; not a prefix-only trie. |
| `atwin_stats` | optional `scope`/`model` | The selected view's counts plus the bound owner's language-feed status. Never global totals. |
| `atwin_validate` | `act`, `term`, optional `sense_id`, `text`, `to`, `reply_to`, `request_key`, `client_id` | Read-only language-mesh grammar check. |
| `atwin_resume` | optional `since`, `limit`, `term_limit`, `term_offset`, `scope`, `model` | Latest handoff, feed delta after it, effective meanings, taxonomy and open clarifications. |
| `atwin_updates` | optional `since`, `limit` | Language feed delta without acknowledging it. |
| `atwin_taxonomy` | none | Owner taxonomy classes with parent links and paths. |
| `atwin_clarifications` | optional `status` open/resolved/dismissed/all, `limit` 1–200 | The distinction queue; current-mode stale items auto-dismiss before the listing. |
| `atwin_describe` | none | T-Box classes, reused vocabularies, properties, SHACL rules, mapping and digests (semantics extra). |
| `atwin_validate_ontology` | none | SHACL + OWL-RL report with inferred sameAs, contradictions, dangling references and digest (semantics extra). |
| `atwin_sparql` | `query`, optional `limit` 1–1,000, optional `infer` | Bounded read-only SELECT/ASK result (semantics extra). |

`atwin_resume` is the fresh-context entry point. If a handoff exists, its cursor
is the default start, so the caller sees the delta the leaving agent had not
consumed. The response includes the handoff state whole, effective meanings
(`effective_definition`, `effective_status`), taxonomy classes and open
clarifications. `scope` defaults to `collated` for resume.

## Write tools

Write tools are exposed only when the server is started with `--write`. They are
advertised with `readOnlyHint: false`. `atwin_sync` is idempotent (it advances to
the same cursor); the mutating tools are not idempotent at the tool level.

| Tool | Input | Result |
| --- | --- | --- |
| `atwin_sync` | optional `since`, `limit` | Reads the feed and acknowledges the returned cursor for this client. Returns `acked_cursor`. |
| `atwin_define` | `term`, `definition`, optional `mode`, `sense_id`, `source`, `confidence`, `note` | Writes a definition to the bound lane. |
| `atwin_ingest` | `text`, optional `author_name`, `role`, `source`, `conversation_id`, `observed_at`, `definitions`, `extract`, `metadata` | Stores one observation in the bound lane. |
| `atwin_act` | `act`, `term`, optional `sense_id`, `text`, `to`, `reply_to`, `request_key` | Emits a typed language-mesh act. |
| `atwin_handoff` | `state` (object), optional `note` | Stores the complete continuation checkpoint and emits a handoff event. |
| `atwin_classify` | `class_ref`, optional `term`, `sense_id`, `confidence` | Assigns a sense to an owner taxonomy class. |
| `atwin_unclassify` | `sense_id`, `class_ref` | Removes one sense classification. |
| `atwin_resolve` | `clarification_id`, `resolution` same/different/dismiss, optional `note` | Resolves a distinction; current-mode agents are limited to same/dismiss above the similarity threshold. |

Every write tool calls the same `require_agent_sync` gate as the HTTP path. A
stale caller receives `language_sync_required`; call `atwin_sync`, then retry
once. The client must not invent or advance a cursor. The lane and model are
fixed at startup; tools do not take an owner.

`atwin_define` and `atwin_ingest` default to the lane's source (`agent` for an
agent lane, `manual` for a human lane). `atwin_ingest` is not idempotent: an
ambiguous failure may have written, so read before retrying. High-rate ingest
can use HTTP's async inbox with an idempotency key; those queue endpoints are not
MCP tools.

`atwin_handoff` accepts a finite JSON object and stores it whole or refuses it
above 65,536 bytes. The state is never truncated. The event feed announces the
handoff. `atwin_resume` returns it and the current shared meanings, so a fresh
agent needs no private handoff message.

`atwin_classify` and `atwin_unclassify` write the owner taxonomy, which is shared
across lanes. A sense can belong to more than one class. The grid overlay draws
shared-class ropes and the parent hierarchy; the taxonomy works without the
semantic extra.

`atwin_resolve` is current-mode consensus. An agent credential may answer `same`
or `dismiss` only when the stored definition similarity is at or above
`ATWINTOLOGY_CLARIFY_AGENT_MIN` (default 0.97); `different` and steward mode
remain human decisions. Current-mode open questions older than
`ATWINTOLOGY_CLARIFY_AUTO_EXPIRE_DAYS` (default 14, 0 disables) are auto-dismissed
on the next queue/resume read and emit a language event. A revision can reopen
the pair.

Repeated agent revisions or challenges on one term trigger a `term_contention`
409. The next allowed write waits for the cooldown (with incident backoff, capped
at 24 hours). The owner's lead lane (`atwintology lead --owner alice --model
architect`, or `ATWINTOLOGY_LEAD_MODEL`) and human writes break the cooldown.
The lock is per owner and normalized term across all lanes; it is not a
per-credential mute.

## Governance and effective meanings

`ATWINTOLOGY_GOVERNANCE=current` is the default. The latest revision is effective
immediately and `effective_status` is `current`; approval is an optional pinned
baseline. `ATWINTOLOGY_GOVERNANCE=steward` makes the approved revision effective
when one exists, and an unapproved meaning is `proposal`. The read tools always
return the effective fields, the raw current revision and the approved baseline,
so a client never has to infer the mode. An agent credential cannot approve or
withdraw; approval is not an MCP tool.

## `atwin_describe`, `atwin_validate_ontology` and `atwin_sparql`

These expose the optional semantic layer described in [ONTOLOGY.md](ONTOLOGY.md).
They do not write and are bound to the session owner. `atwin_sparql` accepts only
SELECT or ASK and refuses SPARQL Update, `SERVICE`, `FROM`, `REGEX`, `REPLACE`
and unbounded property paths. It runs the same separate read-only worker as the
HTTP endpoint, with the 30-second, 1,000-row, 16,000-character, 400-line and
64-pattern bounds. `limit` defaults to 200; `infer` defaults to true. A query that
hits the row limit returns the rows with `truncated: true`.

If the semantic extra is missing or `ATWINTOLOGY_SEMANTICS=off`, these three
tools are not advertised. `atwin_describe` and the HTTP `/api/v1/ontology`
endpoint report the install command when the layer is unavailable.

## `atwin_validate`: read-only language grammar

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
   cursor, max lag and client);
6. term/sense resolution, the actor lane, and `reply_to` existence;
7. idempotent `request_key` deduplication.

A valid result carries `valid: true`, `read_only: true`, the resolved actor and
lane, and `current_cursor`. An invalid result carries `valid: false` and one
issue, with the same safe fields. The validator emits no event or act, does not
create an agent lexicon, reserve an id or advance a cursor. A valid result is
advisory; the write path rechecks inside its transaction.

## Errors

Domain failures at the MCP tool boundary are mapped to fixed, safe messages of
the form `code: message — hint` and become MCP tool errors. Unexpected
exceptions are left to the SDK, which reports a generic tool error and logs the
detail server-side; the client does not receive a Python traceback. Grammar
issues from `atwin_validate` are normal structured results, not MCP errors.

The stdio protocol owns stdout; the server logs to stderr with the
`ATWINTOLOGY_MCP_LOG` level (default `WARNING`). The token is never logged and is
not passed on the command line.

## Contract conformance

- `tests/test_mcp.py` compares `MCPServer.list_tools()` for every read tool with
  a golden JSON schema and asserts that the advertised read-only set contains no
  ingest, define, act, handoff, classify, credential or token tool.
- `tests/test_mcp_write.py` exercises the write mode: sync gate, define, ingest,
  act, classify, handoff and resume.
- `tests/test_mcp_stdio.py` starts the real child over stdio and compares the
  post-transport tool schemas with the golden.
- `tests/test_mcp_parity.py` sends hostile lookup/search inputs and page bounds
  through both HTTP and the MCP path and requires the same refusal/acceptance
  outcome.
- `tests/test_optional_semantics.py` verifies that the core tool set works and
  semantic tools are omitted when the extra is absent.

The supported SDK lines render optional Pydantic fields differently (2.3.x uses
`anyOf`/`default: null`; 2.4.x uses the direct form), so each line has an exact
golden in `tests/golden/mcp_tools-2.3.json` and `tests/golden/mcp_tools-2.4.json`.
Tool names, bounds, annotations and semantics are identical.

## Trust boundary summary

- **Bound owner:** one owner per process; no tool can override it.
- **Bound lane:** `--scope`/`--model`; read tools may request another lane within
  the owner, validated by the shared view resolver.
- **Principal:** from the environment token, re-authenticated per call, with the
  credential's lane and owner. Revocation is immediate on the next call.
- **Read by default:** no write tools are exposed unless the process is started
  with `--write`; write mode requires an agent scope and model.
- **Write gate:** every write tool calls the same sync-cursor check as HTTP. A
  stale caller gets `language_sync_required`.
- **Approval is human:** an agent credential cannot approve or withdraw. Approval
  remains on the HTTP API, CLI and UI.
- **Local process trust:** the owner binding is not a container or OS sandbox.
  The process has direct SQLite access with the local account's permissions.
- **Read lanes:** an agent credential can read its owner's human lane, as on
  HTTP. Write separation is not read secrecy within one owner
  ([SECURITY.md](SECURITY.md)).
- **Transport:** stdio only. No Streamable HTTP or SSE listener is started.

## Tests

```sh
uv sync --extra mcp --extra semantics --extra dev
uv run --extra mcp --extra semantics --extra dev pytest \
  tests/test_mcp.py tests/test_mcp_write.py tests/test_mcp_stdio.py \
  tests/test_mcp_parity.py tests/test_optional_semantics.py -q
```

The deeper contract is in [SECURITY.md](SECURITY.md),
[AGENT_INTEGRATION.md](AGENT_INTEGRATION.md), and
[LANGUAGE_MESH.md](LANGUAGE_MESH.md).
