# Security model

This document is deliberately narrower than "secure". It names the boundary
that exists, who is trusted inside it, and the properties this system does not
provide.

## The claim

ATWINtology is a local **language record with lane separation and provenance**.
It is not an execution control. It cannot prevent an agent from acting, certify
that a model is what it claims to be, or replace permissions on the tools an
agent can use.

What it does provide is:

- a human lane and a separate lane for each agent model;
- a credential that binds an API caller to one owner and one lane;
- a refusal to let an agent credential write the human lane or name another
  model;
- named provenance on every observation, sense, and definition revision;
- an append-only approval record that only the owner or a human credential can
  create, binding one exact revision and the validation digest that was checked;
- visible clarification instead of a silent merge, with current-mode high-similarity agent answers and stale-question expiry recorded as language events;
- a read-only, owner-scoped semantic surface (describe, validate, export and a
  bounded SPARQL worker) that never writes.

A control assessment that needs to know *which person or model produced this
meaning, and when*, can use those properties. A control assessment that needs to
stop a process from running a command needs an execution boundary elsewhere.

## Threat model

**In scope**

- A local process on the same OS account that can open the loopback port or read
  the data directory. It can read the store; it can use open mode or a token if
  it has one. It cannot be told apart from the user's own tools.
- A browser page from another origin trying to write to the service. It is
  stopped by the `Origin` check when a browser sends `Origin`.
- An agent that has a scoped credential but tries to write a different lane,
  choose another model id, create a credential, create an owner, seed a demo, or
  resolve a human distinction. It is refused with `403`. Queued work keeps the
  resolved lane/model and principal descriptor; the worker rechecks both lane
  rules and credential revocation before applying the observation.
- A remote client on a non-loopback bind when a token is configured. It must
  present a bearer token and is confined to its principal.
- Accidental data loss from an unlabelled reset, an unbounded request, a malformed
  model response, or a failed write transaction.
- An agent that writes from a stale understanding of the shared vocabulary. The
  language mesh refuses the write until the agent has acknowledged the current
  feed (with a bounded lag), rather than silently letting the two languages drift.
  The honesty of the agent after it syncs is still the agent's responsibility.
- An agent that treats another agent's act or definition as an instruction. The
  act is untrusted data; the skill says so and the UI encodes it as text.
- A malicious or compromised MCP client host. The host decides which exposed
  tools to call and can read the process environment. The server's MCP surface
  must stay read-only and re-check the credential and lane on every call; the
  host itself is outside the enforcement boundary. See the MCP trust boundary
  below.

**Out of scope**

- A different OS user, administrator, root access, malware, or physical access.
  There is no encryption at rest.
- A stolen token. Credentials are bearer material; anyone holding one can use it
  until it is revoked. Revocation is durable, but a copy remains a copy.
- A compromised local model endpoint. The service validates the JSON shape and
  checks extracted terms against the utterance, but it does not prove the model
  is honest.
- Traffic confidentiality. Non-loopback HTTP is still HTTP; use a TLS-terminating
  reverse proxy if the network is not trusted.
- Denial of service by an authenticated client that is willing to spend the
  server's CPU or write budget. There is no rate limiter. The queue gives a
  bounded producer wait but not a bounded backlog; one observation is capped at
  512 distinct terms and one async batch at 100 items.
- The authenticity of the word "agent". A credential identifies a lane; it does
  not attest that the process on the other end is that model. A credential that
  ignores the shared feed can still keep a private code word; the service cannot
  force an agent to mean what it says.
- A complete message transport. The feed is a pull delta with a cursor, not a
  delivered queue. An offline agent resumes from its last acknowledged event or
  resyncs from the current lexicon; a gap beyond the retained history is reported
  as `resync_required`.
- A compromised MCP host, or any process that can read the local account's
  environment or database. It can invoke any exposed tool, use any token it was
  given, and read the store directly. The owner binding is not an OS sandbox.

### MCP trust boundary

The stdio MCP server is an agent attachment, not an enforcement boundary. It is
read-only by default when launched by hand; `--write --scope agent --model
<model>` explicitly exposes the bound agent lane's write tools. The one-command
`atwintology install` attaches the agent's own lane in write mode by default and
installs the always-loaded language rule; `--read-only` keeps that attachment
read-only. The write tools remain scoped to the credential's owner, lane and
model, and every MCP write still needs the current sync cursor. Approval and
withdrawal remain human-only, but in the default `current` mode an agent's
definition is effective immediately; it does not wait for an approval. The MCP
process runs as the local account; a malicious agent host can invoke any exposed
tool. Therefore the server must
re-check principal/lane binding per call, require the same sync cursor for
writes, never accept an owner override, never fall back to the HTTP master token,
and its owner binding is not an OS sandbox.

What the server enforces:

- **Per-call principal and lane binding.** `ATWINTOLOGY_MCP_TOKEN` is
  authenticated on every tool call; the credential's owner, kind, and model are
  the principal. Revocation takes effect on the next call. `scope` and `model`
  are validated by the shared view resolver and cannot leave the bound owner or
  the credential's lane. No tool has an `owner` parameter, so a model cannot
  override the startup owner.
- **Writes are opt-in.** Without `--write`, the read-only server has no ingest,
  define, record, act, handoff, classify, resolve or approve/withdraw tools. With
  `--write`, the write tools call the same `require_agent_sync` gate and lane
  checks as HTTP; the process must be started with `--scope agent` and a model
  the credential may write. Approval and withdrawal are never MCP tools.
  `atwin_resolve` is available only in --write and, for an agent credential,
  only in current mode for `same`/`dismiss` at or above the configured
  similarity threshold; `different` and steward mode stay human. The current-mode
  expiry policy marks stale questions dismissed with an actor labelled
  `system/current-mode`. `atwin_validate` runs the language-mesh act grammar in a no-write mode: it
  emits no event or act, creates no agent lane, and reserves no id, request key,
  or cursor. `atwin_describe`, `atwin_validate_ontology` and `atwin_sparql` are
  read-only and optional; the SPARQL worker uses a read-only SQLite connection
  and refuses SPARQL Update, `SERVICE`, `FROM`, `REGEX`, `REPLACE` and unbounded
  paths. A valid result is advisory; the write path rechecks inside its
  transaction.
- **No master-token fallback.** If `ATWINTOLOGY_TOKEN` is set, the MCP process
  refuses to start without `ATWINTOLOGY_MCP_TOKEN`. It does not silently inherit
  the HTTP master credential.
- **Tool binding, not a sandbox.** The owner binding constrains the MCP surface.
  The stdio process has the local account's direct SQLite and environment
  access; that access is not narrowed by the bound owner.
- **Hooks are local code.** The Claude Code hook entry points run with the local
  account's access, read the hook's git and transcript input, and write to the
  same local store. They are opt-in. The harvest sends the selected transcript
  and diff text to the configured chat model; that is a configured egress path,
  not a new network endpoint. Hook output is labelled as reference data and is
  not allowed to become a write or a cursor acknowledgement. A failed hook is
  reported on stderr and does not block the coding turn.
- **Branch stores are separate trust domains only if their files are.** A branch
  workspace is another SQLite file under the same home. A host with account
  access can read it, and a merge is an explicit operator command, not an
  automatic git hook. The merge's `skip` strategy refuses to overwrite a main
  sense changed since the snapshot; `overwrite` is a deliberate choice. The
  per-owner lead lane is a workflow tie-breaker, not an authentication role; only
  the owner's human credential or the master can set it.

Consequences:

- **Host compromise.** A malicious or compromised host controls which tools are
  called and can read the process environment, so it can exercise the full
  authority of the token it was given, not only the exposed tools. In write mode
  it can use the bound lane's write tools; if that token is a master credential,
  the host can also write through HTTP. Give the MCP process a scoped agent
  credential and revoke it when the host is retired; the MCP surface is not a
  containment for the token.
- **Token placement.** `ATWINTOLOGY_MCP_TOKEN` belongs in the environment, not
  in process arguments, which are visible to other local processes. An
  environment variable is readable by the host and by other processes on the
  same local account, so it is not a secret store. The server never logs the
  token and never accepts it as a tool argument. A token known to a compromised
  host is a bearer credential for its full authority.
- **No transcript.** The MCP tools do not receive the conversation and cannot
  force a recall or a write; a tool call is not proof of model intent. The
  server keeps no conversation transcript and offers no approval tool; approval
  is a human action on the HTTP API, CLI or UI. The write tools enforce the same
  `409` sync gate and per-call lane checks as HTTP; a malicious host can still
  ignore the instructions, which is why MCP is a native client path and not an
  enforcement of model intent. The service remains the authority.

## Identity and lanes

| Principal | Read | Write |
| --- | --- | --- |
| open mode (no `ATWINTOLOGY_TOKEN`) | every owner | every human/agent lane |
| master (`ATWINTOLOGY_TOKEN`) | every owner | every lane |
| human credential | its owner | `human:<owner>` |
| agent credential | its owner | `agent:<owner>:<model>` |

The owner id, model id, and principal are checked at the service boundary, not
only in the browser. A contradictory `owner`, `author_kind`, `model`, or `scope`
is rejected, not silently corrected. An agent credential sees only itself in
`GET /credentials`; a human credential sees only itself; only the master sees the
list. The master is required for cross-owner reads and translations. In open
mode there is no principal, so cross-owner operations work by design.

The human lane is authored by the person. The service does not let an agent
credential write it. That protection assumes the agent does not also hold the
master token or the filesystem path to the database. If it does, the OS boundary
has already been crossed.

## Credentials

- A token is `atl_a_…` or `atl_h_…` followed by 32 random bytes, URL-safe encoded
  (about 256 bits of entropy).
- Only a SHA-256 digest, a 12-character display prefix, and non-secret metadata
  are stored. The plaintext token is shown once at creation.
- Revocation sets `revoked_at`; the row remains so revocation is durable.
- There is no expiry, password login, account loop, or mfa. This is a local tool.
- `ATWINTOLOGY_TOKEN` is a master secret. Use a long random value and keep it out
  of shell history, process listings, and prompt logs. If it leaks, regenerate it
  and revoke issued credentials.
- A non-loopback bind refuses to start without a token. That is a startup guard,
  not a claim that the resulting HTTP connection is encrypted.

The browser stores its token in `localStorage` after the auth gate. That is
appropriate for a local-only interface with no third-party scripts, but any
script that can execute in the page's origin can read it. The interface uses DOM
text nodes, not `innerHTML`, and serves a deny-by-default CSP. If you do not need
server auth, use loopback open mode rather than putting a master token in the
browser.

## Async queue

`POST /ingest` with `"async": true` validates the same lane rules, stores the
resolved owner, lexicon, author kind, model, and a principal descriptor in the
`inbox` row, and returns a receipt. It does not store the bearer token. The
worker reconstructs the principal from that descriptor and rechecks that the
credential is still present and not revoked before applying the observation; a
revoked credential cancels the queued item. `serve` starts the worker by
default; `--no-worker` leaves supervision external.

A client `Idempotency-Key` (or `request_id`) is scoped to the owner. The stored
payload hash must match on replay; a different payload under the same key is
`409`. The synchronous path is still append-only. A queue lease token is held
in memory by the worker; a second worker cannot overwrite a finished row with an
old token. The queue is local trust: a process that can open the data file can
read queued payloads and is outside this boundary.

The queue uses SQLite WAL with `synchronous=NORMAL`: committed work survives a
process crash, but the last transaction may be lost on power failure. This is
the same durability trade-off as the lexicon store, not a power-loss guarantee.

## Agent language mesh

- `language/updates`, `language/ack`, `language/act`, and `language/agents` are
  owner-scoped. A non-master credential can read and act only for its own owner.
  Cross-owner acts require the master token or local open mode.
- The act's sender kind, model, and credential are derived from the principal.
  The body cannot choose a different sender. An agent still cannot write another
  model's lane in the sense itself.
- The language feed exposes the owner's definitions and acts to the owner's
  agents, which already can read the owner's lexicons. It does not widen that
  read boundary. A client that can read the store can read the feed and the acts.
- An act or note from another agent, like a model-produced definition, is
  untrusted output. It is JSON data rendered as text; it is not an instruction to
  execute. An agent that treats a peer's act as a command has crossed a trust
  boundary on its own.
- The strict sync gate is a consistency control, not authentication. It forces a
  recent acknowledged cursor before a write; it does not prove the agent is a
  particular model, and it does not prevent an agent that ignores the protocol
  from keeping a private vocabulary in its own context. The shared feed is the
  auditable path, not a jail.
- A client can create language events and acts within its owner until a global
  rate or backlog bound is added. The event log is a local SQLite table and can
  grow; the master can prune it. The term-contention guard throttles repeated
  changes or challenges on one word; it is not a global per-agent rate limit.
  There is no push delivery.
- `language_sync_required` returns only cursor/lag facts for the caller's own
  credential. It does not reveal another agent's cursor. `language/agents` is
  owner-scoped and shows the owner's agent instances.
- The strict gate can be disabled with `ATWINTOLOGY_AGENT_SYNC=off`; in open mode
  there is no principal check at all. Both are deliberate local-only settings.

## HTTP boundary

- Default bind: `127.0.0.1:8755`. A non-loopback bind requires a token at
  configuration time.
- A request whose `Host` is not the configured host, `localhost`, `127.0.0.1`,
  `::1`, or an allowlisted origin host is refused. This blocks the common
  DNS-rebinding path to a local service.
- Browser writes (`POST`, `DELETE`) require a same-origin `Origin` or an entry in
  `ATWINTOLOGY_ALLOWED_ORIGINS`. Requests without `Origin` are CLI/agent calls.
  This is CSRF protection, not authentication.
- Request bodies must be `application/json` with a valid `Content-Length` and are
  capped (2 MB). A body that exceeds the cap is refused with `413` before it is
  read.
- Batch requests are capped at 100 observations; definitions at 64; text at
  20,000 characters by default; a batch item that fails is reported at its index
  rather than silently dropped.
- API errors use fixed local labels. Error text from a model endpoint is not
  copied into responses or logs.
- The static UI is served only from the package's web directory. Path traversal
  is refused; the frontend is not a general static file server.
- `GET /api/v1/health` is public and reports name, whether auth is required, the
  governance mode, and whether the optional semantic layer is available; version
  is included only when the caller is authenticated. It does not return tokens,
  paths, or model credentials.
- **Approval is human-only.** `POST /api/v1/approve` rejects an agent credential,
  and a credential from another owner is refused. In current mode the approval
  is an optional pinned baseline; in steward mode it is the effective meaning.
  The approval pointer change and the append-only `sense_approvals` row are
  committed in one transaction only after the focus graph conforms; a failed
  SHACL/OWL/dangling check rolls back and returns `422 validation_failed` with
  the report. Approval requires the semantic layer; a write in current mode does
  not.
- **The semantic endpoints are read-only, optional and owner-scoped.** Describe,
  validate, export, mapping and approval history require owner read authority.
  SPARQL runs in a child process with a read-only SQLite URI, no network, bounded
  resources and a hard timeout. It cannot write the store or reach another owner.
  With the extra absent or `ATWINTOLOGY_SEMANTICS=off`, `/ontology` reports the
  disabled state, the ontology validate/export/mapping/SPARQL endpoints and
  `/approve` return `503`, while `/approvals` history remains available; the core
  paths do not import RDFLib.
- **The shipped ontology is trusted package data.** The T-Box, SHACL shapes and
  generated R2RML are files in the installed package; a local account that can
  rewrite them can change what validation means. The describe report exposes the
  loaded T-Box, shapes and mapping digests so a caller can compare what it
  expected with what the process loaded. The digest is not a signature or a
  provenance proof.

## MCP attachment

The stdio MCP server (`atwintology.mcp.server`) is an adapter over the same
`LexiconService`, `RetrievalService`, `TaxonomyService` and optional
`SemanticService` as the HTTP API. It adds no domain rules. It is **read-only by
default**; `--write --scope agent --model <model>` exposes write tools for the
bound agent lane with the same sync gate as HTTP.

- **Owner binding:** one owner is fixed at startup. No tool accepts an `owner`
  parameter, so a model cannot point the process at another owner's lexicon.
- **Principal:** the credential comes from `ATWINTOLOGY_MCP_TOKEN`, never from a
  tool argument. It is re-authenticated on every call, so revocation takes
  effect on the next call. When the HTTP master token (`ATWINTOLOGY_TOKEN`) is
  set, the MCP server refuses to start without its own token; it does not fall
  back to the HTTP master credential.
- **Read lanes:** scope/model selection goes through the same `resolve_view` and
  owner checks as HTTP. An agent credential can read its owner's human lane;
  write separation is not read secrecy inside one owner. The default lane is
  fixed at startup; a tool may request another lane within the same owner.
- **Grammar:** `atwin_validate` runs the language-mesh act validation through a
  private no-write mode of `language_act`. It shares the act kind, term/sense,
  reply target, addressed-owner, actor-lane, and sync-gate rules with the HTTP
  act. It emits no event or act, does not create the actor's lane, and does not
  reserve an id, request key, or cursor. A valid result is advisory; the write
  path rechecks inside its write transaction and remains the authority.
- **Write gate:** `atwin_sync` reads and acknowledges the cursor; every write
  tool calls `require_agent_sync` with the same client id. A stale write returns
  `language_sync_required`. The lane and model are fixed at startup. Human
  credentials cannot write an agent lane; agent credentials cannot approve.
- **Enforcement:** MCP tools are model-controlled and cannot see the transcript.
  The host adapter's pre-turn injection and the `409` gate remain the
  enforcement points; the MCP write mode enforces the same service checks, not a
  sentence or model intent. The MCP is a native client path, not an execution
  sandbox.
- **Local process boundary:** the stdio process has the local account's direct
  SQLite access. The owner binding is not an OS/container sandbox. Do not give a
  master token to an untrusted caller or expose the stdio process's credentials.
- **Transport and errors:** stdio owns stdout; logs go to stderr. Domain failures
  become fixed `code: message — hint` tool errors. Unexpected exceptions are
  reported generically to the client and logged server-side; the client gets no
  Python traceback. The token is never logged or placed in process arguments.
- **Read lanes and statistics:** `atwin_stats` is owner-scoped and returns the
  selected view plus the owner's language-feed status, never global totals.

The tests for this surface are in `tests/test_mcp.py` (read tool surface, owner
binding, per-call auth, revocation, read-lane parity, structured grammar issues,
no-write validation, and HTTP act parity), `tests/test_mcp_write.py` (write
mode, sync gate, define, ingest, act, classify, handoff and resume),
`tests/test_optional_semantics.py` (core tools without the extra), and
`tests/test_mcp_stdio.py` (real stdio initialize/list/call handshake). See
[MCP.md](MCP.md).

## Data handling

- The main store is a single SQLite file under the configured home; branch workspaces are separate files under `workspaces/`. The default home
  is `.atwintology` in the user's profile. The directory is not automatically
  encrypted or permission-hardened; use OS controls and backups appropriate to
  the machine.
- Logging is local. HTTP access logs are at debug level; model provider error
  strings are not forwarded into API responses.
- The configured embedding/chat endpoints receive the text they are asked to
  embed or extract. With the default localhost endpoints and local models, that
  traffic stays on the machine. Configuring a remote OpenAI-compatible URL is a
  deliberate transfer of that text to that endpoint.
- `extract` is opt-in. With no chat model, definition extraction is reported as
  degraded instead of inventing a definition.
- There is no telemetry, callback, account, or cloud index. The frontend loads
  only local assets and fonts.
- Backup copies are full copies of the store. Protect and expire them like the
  original.

## Reindex and live services

Changing the embedding space is a maintenance operation. The CLI takes a backup
by default and performs all vector/metadata updates in one transaction. A
service still running in the old space will refuse subsequent embeddings once
the metadata changes, rather than mixing fields; it must be restarted. The
reindex does not re-assign past senses, so a change of model can leave old
sense-assignment decisions in place with new vectors. Treat it as a deliberate
vector migration, not a semantic reset.

## Operational checklist

- Keep the bind on loopback unless you have a token and a transport boundary.
- Set a long random master token; do not commit it. Issue per-agent credentials.
- Do not paste the master token into an agent prompt. The agent should hold its
  own scoped credential.
- For the MCP attachment, put the token in `ATWINTOLOGY_MCP_TOKEN`; do not put it
  in process arguments. Use an agent credential when the process should be
  limited by lane. The MCP owner binding is not a sandbox for other local
  processes that can read the database.
- Revoke a credential when a model or agent installation goes away.
- Stop the service before `reindex`. Keep the automatic backup.
- Treat the database and its backups as private data.
- If a model endpoint is remote, decide explicitly whether the text may leave the
  machine.
- Do not represent this store as an execution approval, a monitoring product, or
  proof of a model's intentions. It records language and provenance.
- Enforce the language mesh (`ATWINTOLOGY_AGENT_SYNC=strict`, the default) for
  agent credentials. A `client_id` is an instance cursor label, not a trust
  boundary: the credential is the principal. Issue one credential per agent or
  model when they need separate trust. Prune the event log deliberately; a
  pruned cursor needs a resync from the lexicon.
