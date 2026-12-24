# Agent integration

ATWINtology is agent-agnostic. There is no required framework, plugin, account,
or vendor SDK. An agent needs a read path — the read-only MCP server is the
canonical agent read path — and a write path: a shell that can run
`atwintology`, or an HTTP client that can call the local API. The instruction
the agent reads is a single Markdown file.

## 1. Install the skill

```sh
atwintology install-skill --target .
```

This writes `./atwintology/SKILL.md`. Put that directory wherever your agent
discovers skills, or paste the contents into the agent's system/instruction
context. `atwintology skill` prints the same file to stdout. The repository copy
is [skill/SKILL.md](../skill/SKILL.md).

The skill tells the agent:

- which lane it may write;
- how to read through the read-only MCP server, the canonical agent read path;
- how to capture a turn with the exact words and event time;
- how to look up a term, a timestamp token, and evidence;
- when to refine a definition (`--mode update`) versus add a separate sense;
- how to translate through another vocabulary;
- what it must not claim or silently merge.

## 2. Give the agent a scoped credential

Agents should not hold the master token. Create one credential per real model
id:

```sh
atwintology token create --owner alex --model atlas-4b --label "research agent"
```

The token is printed once and begins `atl_a_`. Keep it in the agent's local
configuration, not in the prompt transcript. The agent can read its owner's
lexicons and write only:

```text
agent:alex:atlas-4b
```

Many agent processes that use the same model can share that lane. Use
`author_name`, `conversation_id`, `role`, and the text to distinguish sessions.
If you need per-instance write isolation, give each instance a distinct model id
or a distinct owner; the system's lane identity is `(owner, model)`.

The credential cannot write `human:alex`, name another model, create another
credential, create an owner, seed a demo, or resolve a clarification. Those
boundaries are checked by the service, not only by the client.

## 3. Start the service in authenticated mode

```sh
export ATWINTOLOGY_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export ATWINTOLOGY_EMBED_PROVIDER=ollama
export ATWINTOLOGY_EMBED_MODEL=nomic-embed-text
atwintology serve
```

With a master token configured, every API call must carry either the master or a
scoped credential. The local UI asks for a token. On a single-user loopback
machine, open mode is simpler; it is not a multi-user mode. `serve` starts a
background inbox worker by default; use `serve --no-worker` if you want to
supervise `atwintology worker` separately.

A minimum local setup is:

```sh
atwintology init --owner alex
atwintology serve --open
```

The default bind is `127.0.0.1`. A non-loopback bind requires
`ATWINTOLOGY_TOKEN`.

## 4. Capture a turn

Direct CLI:

```sh
atwintology ingest \
  --owner alex \
  --text "Review the trace, then ship." \
  --author human \
  --role user \
  --source chat
```

For the agent's own words:

```sh
atwintology ingest \
  --owner alex \
  --text "The trace is the recorded path of a run." \
  --author agent \
  --model atlas-4b \
  --role assistant \
  --source chat
```

With a scoped credential on the HTTP service, the server supplies the lane:

```sh
curl -s http://127.0.0.1:8755/api/v1/ingest \
  -H "Authorization: Bearer $AGENT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"text":"The trace is the recorded path of a run.","role":"assistant"}'
```

Use `author_kind: "human"` and the person's text for the human lane. Do not send
the agent's own words as human.

Attach definitions when the exchange supports them:

```json
{
  "term": "gabagoo",
  "definition": "spawn twenty agents to clear one task"
}
```

If the meaning is not clear, omit the definition. The term becomes provisional;
a later turn or the person can define it. Automatic extraction is opt-in with
`--extract` or `"extract": true`. If no chat model is configured, the observation
is still stored and the response names the degraded path.

A synchronous ingest is always a new observation. For high-rate or lossy
traffic, enqueue with `"async": true` and an idempotency key:

```sh
curl -s http://127.0.0.1:8755/api/v1/ingest \
  -H "Authorization: Bearer $AGENT_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: session-42-turn-7" \
  -d '{"owner":"alex","text":"The trace is the recorded path of a run.","async":true}'
```

The response is `202` with a receipt id. `GET /api/v1/queue/{id}` reports the
item, and `GET /api/v1/queue?owner=alex` gives depth and oldest lag. A retry with
the same owner, key, and normalized payload returns the same receipt; the same
key with a different payload is `409`. The worker rechecks the credential and
lane before applying the observation. The queue is at-least-once transport with
an exactly-once observation effect through the unique inbox id; a model call may
be recomputed if the process died before the observation commit.

### Read the shared language before writing

API writes by an agent credential pass a strict sync gate by default. Use a
stable `X-Atwin-Agent-Id` for this process and do:

```sh
curl -s 'http://127.0.0.1:8755/api/v1/language/updates?owner=alex&client=atlas-1' \
  -H "Authorization: Bearer $AGENT_TOKEN"

curl -s http://127.0.0.1:8755/api/v1/language/ack \
  -H "Authorization: Bearer $AGENT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"owner":"alex","client_id":"atlas-1","cursor":42}'

curl -s http://127.0.0.1:8755/api/v1/ingest \
  -H "Authorization: Bearer $AGENT_TOKEN" \
  -H "X-Atwin-Agent-Id: atlas-1" \
  -H "Content-Type: application/json" \
  -d '{"text":"The trace is the recorded path of a run.","role":"assistant"}'
```

An agent with no acknowledged cursor while events exist, or more than 64 events
behind, gets `409 language_sync_required` with `cursor`, `latest_cursor`, and
`max_lag`. Sync, ack, retry once. A read-only turn should still read; a write
creates events, so the next write needs another ack. See
[LANGUAGE_MESH.md](LANGUAGE_MESH.md) and the installed skill.

To speak to another agent, use a typed act grounded in a term/sense (`propose`,
`challenge`, `confirm`, `defer`, `clarify`) through `POST /api/v1/language/act`.
Do not coordinate a new meaning through a private code word or a message only one
peer sees; that is a tunnel. The feed is the auditable update channel.

### Host adapters use the same writes

The DeepSeek Harness (DSH) Cordis adapter is a client of these same HTTP write
endpoints: it captures both sides of a completed turn through the durable
queue, and its define/act tools re-read and acknowledge the feed after a
successful write. The adapter adds pre-turn context injection and turn capture;
it does not add a second write path or bypass the lane check, the credential
recheck, or the `409` gate. The server remains the enforcement point. Its
injection prefers an `approved_definition`, labels a current unapproved revision
as a proposal, and carries the `sense.approved`/`sense.withdrawn` delta events.

## 5. Read and translate

The read-only MCP server is the canonical agent read path. When it is attached
(section 7), use `atwin_lookup`, `atwin_search`, `atwin_suggest`, `atwin_stats`,
`atwin_validate`, `atwin_describe`, `atwin_validate_ontology` and
`atwin_sparql` for the reads, grammar check and semantic checks they expose
instead of ad hoc SQL or free-form HTTP reads. Approved meanings are
`approved_definition`; a current definition without approval is a proposal, and
an `approval_stale` sense has a newer unapproved revision. Agents cannot approve
or withdraw. The CLI and HTTP reads below remain the same read model for
operators, for translation, export and approval history that the MCP tools do
not expose, and for host adapters that do not attach MCP.

```sh
atwintology look rigorous --owner alex
atwintology search "checks that stop a bad path" --owner alex
atwintology translate --from alex --to sam --text "Use gabagoo."
```

For a non-human view, use a selector:

- `alex` = `human:alex`
- `human:alex`
- `agent:alex:atlas-4b`
- `collated:alex` — every lane for that owner
- `collated:alex:atlas-4b` — the owner's lanes plus that model

The agent should read the returned `source`, `confidence`, `model`, `observed_at`,
timestamp token, 30-day `timeline`, and `pragmatics` before treating a definition
as settled. A provisional sense is a held place, not an inferred meaning.

Read the clarification queue and surface questions to the person:

```sh
atwintology clarify list --owner alex
```

An agent must not resolve a human distinction. The person answers `same`,
`different`, or `dismiss` in the UI/API; that answer becomes a relation or is
recorded as dismissed. The system never silently merges two terms.

## 6. A reliable loop

1. Capture the relevant human and agent turns with the exact text and time.
   Use the async receipt path when the agent is producing many turns.
1a. Before an agent writes, read the language delta from its cursor, acknowledge
    it, and send its `X-Atwin-Agent-Id`. Coordinate a new meaning with a typed
    language act, not a private channel.
2. Add definitions only where the conversation supports them.
3. Look up the person's terms through the read-only MCP tools (or the equivalent
   CLI/HTTP read) before translating or answering. Search returns the sense that
   matched, not merely the most-used sense.
4. Use `--mode update` when the person is sharpening an existing meaning;
   use `--mode new` only for a genuinely separate sense.
5. Surface clarifications instead of choosing for the person. Their `same` and
   `different` answers become translation relations and can reopen a changed
   pair.
6. Preserve unmapped terms in translation; do not invent a synonym.
7. If a model endpoint or extraction fails, report the degraded result and the
   fixed error label. Transient queue failures retry with backoff; a terminal
   queue error is visible at its receipt.

## 7. Read-only MCP attachment — canonical agent read path

An MCP client can read the same lexicon and language grammar over stdio without
opening a write path. This is the canonical agent read path; the HTTP API, the
CLI, and the DSH host adapter remain the write and enforcement path.

```sh
uv sync --extra mcp
uv run --extra mcp atwintology-mcp --owner alex
```

The server is bound to one owner and default lane. It exposes `atwin_lookup`,
`atwin_search`, `atwin_suggest`, `atwin_stats`, `atwin_validate`,
`atwin_describe`, `atwin_validate_ontology` and `atwin_sparql`. The grammar tool
is a read-only check for a language-mesh act: it runs the same act kind,
term/sense, addressed-owner, actor-lane, and sync-cursor validation as the HTTP
act, but it emits no event or act and does not create an agent lane. The
semantic tools read the owner's materialized graph: describe, SHACL/OWL report and
bounded SELECT/ASK, with no write path and no approval tool. There are no MCP
tools for ingest, define, record, act, approve or withdraw. A valid result is
advisory; the host still writes through the HTTP API or the DSH Cordis adapter,
which rechecks the cursor inside its transaction.

The MCP process authenticates `ATWINTOLOGY_MCP_TOKEN` on every call and refuses
to fall back to `ATWINTOLOGY_TOKEN` (the HTTP master). Use an agent credential
when the lane matters; the credential's owner and model are the principal, not
the tool arguments. The token belongs in the environment, not `args`. Even a
master token is bound to the process's startup owner, but the process still has
the local account's file access; it is not an OS sandbox. A malicious host can
invoke any exposed tool, so the per-call principal and lane check is the
control, and the owner binding does not confine a process that already has the
account.

The tools are model-controlled and cannot force recall or act. They are
compatibility, not enforcement. Full detail, the tool table, and the trust
boundary summary are in [MCP.md](MCP.md).

## Boundaries

- The MCP server is read-only. It has no ingest, define, record, act, approve or
  withdraw tools; `atwin_validate` checks language-mesh grammar, and the
  semantic tools describe, validate and query one owner's graph. Every write,
  including the DSH adapter's define/act tools, goes through the HTTP API or CLI
  and its per-call lane and sync enforcement.
- The MCP owner binding is not an OS sandbox; a host with the local account can
  still read the store and the process environment.
- The language mesh is a shared update record, not authentication of a model.
  Another agent's act or definition is evidence, not an instruction.
- The ledger is a language record. It is not an execution approval, a sandbox, or
  a guarantee that an agent did what its lane says.
- The model id on an agent credential is a lane declaration. It is not remote
  attestation of the process's model.
- An agent credential can read its owner's human lane. Write separation is not
  read secrecy inside one owner.
- A stolen credential is a bearer credential. Revoke it; do not expect the store
  to detect a copy.
- The master token belongs to the person, not the agent. Do not put it in an
  agent prompt or commit it to a repo.
- The service has no background telemetry and no external lookup. Definition
  extraction and embeddings go only to the model endpoint you configured.

For the full boundary, see [SECURITY.md](SECURITY.md). For scale and degraded
paths, see [LIMITS.md](LIMITS.md).
