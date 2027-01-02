# ATWINtology for the DeepSeek Harness

A Cordis plugin that puts the lexicon at the **turn boundary**, where a skill
cannot.

**No ATWINtology HTTP service or web view is required.** The agent lane uses the
shipped stdio MCP server (`atwintology-mcp`); the human lane uses the local CLI
(`atwintology ingest`). Both read and write the same local SQLite store. The
optional viewer is a separate convenience, not a dependency.

- **Before a model request** (`system-prompt/assemble`) it calls `atwin_sync`
  over MCP to read and acknowledge the agent's language delta, searches the
  prompt terms with `atwin_search`, and injects a bounded block as untrusted
  reference data. Effective meanings are preferred; current/steward labels are
  preserved. Approval itself remains a human action in the CLI or UI; the plugin
  does not expose an approval tool.
- **At the end of a completed turn** (`session/event`) it captures the exact
  human and assistant text. The human message goes through the local CLI
  (`atwintology ingest --author human --async --request-key ...`) and the adapter
  immediately drains that inbox with `atwintology worker --once`, so no
  `atwintology serve` and no web view is needed for the human lane. The assistant
  message goes through the agent-lane MCP tool `atwin_ingest`. An agent-scoped
  MCP server cannot write the human lane, which is why the CLI is the human path.
- It is **fail-open**: a missing, slow or misconfigured MCP server never blocks
  the agent. Recall and capture degrade quietly to no context/no capture, and the
  tools return the failure to the model.

The MCP child starts **once**, at plugin apply, and is reused; it is not
respawned per call. It is launched with:

```text
atwintology-mcp --owner <owner> --scope agent --model <agentModel> \
  --write --client-id <clientId>
```

The agent credential is passed in `ATWINTOLOGY_MCP_TOKEN`, never in the
argument list. The strict read-before-write cursor gate remains in the service.
The adapter does not pass `--detect-workspace`; to put both the MCP agent lane
and the CLI human lane in a branch-scoped store, set `ATWINTOLOGY_WORKSPACE` in
the DSH process environment, which both children inherit.

## The five DSH tools

| Tool | MCP tool | Use |
| --- | --- | --- |
| `atwintology_look` | `atwin_lookup` | Read one term's senses, provenance, revisions, and use history. |
| `atwintology_search` | `atwin_search` | Find terms by query. |
| `atwintology_sync` | `atwin_sync` | Read and acknowledge the owner's language delta. |
| `atwintology_define` | `atwin_define` | Write a new or revised meaning to this agent's lane. |
| `atwintology_act` | `atwin_act` | Send a typed act (`propose`, `challenge`, `confirm`, `defer`, `clarify`). |

The DSH schemas and names are unchanged. `atwintology_define` and
`atwintology_act` call `atwin_sync` after a successful write and return the
fresh language context in the tool result, so the next write and the turn-end
capture start on a current cursor. A stale write still receives the server's
`language_sync_required`; the tools do not bypass the gate.

## Agent-to-agent language acts

Typed acts (`propose`, `challenge`, `confirm`, `defer`, `clarify`) are the
agent-to-agent channel. A private vocabulary or a code word shared with one
peer is a tunnel: it leaves the person and the other agents out of the update.
A shared meaning belongs in the lexicon and is announced with an act. The plugin
does not replace the person's authority over approvals.

## Setup

### 1. Create the agent token

```sh
atwintology token create --owner frost --kind agent --model deepseek-flash \
  --label "DeepSeek Harness"
```

Copy the token (it is shown once). This also creates the owner if it does not
exist; the agent lane is created by the first write. The credential must name the
same owner and model the plugin is configured with: `--write` requires
`--scope agent`, and the service binds writes to the credential's model lane. Do
not use the master token. The human lane needs no credential.

### 2. Make both commands available

`atwintology-mcp` is the agent path and `atwintology` is the human-capture path.
Both must be on the PATH of the process that runs the Harness, or set
`mcpCommand` / `cliCommand` to absolute paths. The CLI requirement is real: the
human lane is recorded by the local CLI (`ingest` and `worker --once`), not by
the agent-scoped MCP server.

### 3. Install the plugin in a DSH profile

Use the profile your Harness runs (`web` or `desktop`). The plugin is a local
package. Link it and add it to that profile's bundles:

```json
// ~/.dsh/profiles/<profile>/package.json
"dependencies": {
  "@local/atwintology-mesh": "link:C:/Users/you/.../ATWINtology/integrations/dsh-atwintology"
},
"dsh": {
  "profile": {
    "bundles": ["@deepseek-ai/dsh-base", "@local/atwintology-mesh", "..."]
  }
}
```

Then install the link and add this plugin row to the profile's
`cordis.patch.yml`:

```yaml
- id: atwintology-mesh
  name: '@local/atwintology-mesh'
  config:
    owner: frost
    agentModel: deepseek-flash
    clientId: dsh-web
    mcpCommand: atwintology-mcp
    cliCommand: atwintology
```

Set `ATWINTOLOGY_MCP_TOKEN` in the environment that launches the Harness, or
put `agentToken: atl_a_...` in this private profile patch. Do not put the token
in a committed file. The old `baseUrl` and `humanToken` settings are no longer
used; the plugin warns if they are still present.

Restart the Harness after changing the profile. Verify the plugin by asking a
question; `[atwintology]` lines in the DSH log report MCP startup, recall or
capture failures. No `/language/agents` HTTP route is needed; inspect the store
with the `atwintology` CLI or the optional viewer.

The same `atwintology-mcp` server and agent credential are the ones used by the
other MCP clients in this repository; the DSH adapter uses that local path
instead of an HTTP API.

## Configuration

| Field | Default | Environment fallback | Meaning |
| --- | --- | --- | --- |
| `owner` | `frost` | `ATWINTOLOGY_OWNER` | Bound owner. |
| `humanName` | `Frost` | `ATWINTOLOGY_HUMAN_NAME` | Author name recorded for the person's lane. |
| `agentModel` | `deepseek-flash` | `ATWINTOLOGY_AGENT_MODEL` | Agent lane and MCP `--model`. |
| `clientId` | `dsh-web` | `ATWINTOLOGY_CLIENT_ID` | Stable sync-cursor client id. |
| `agentToken` | empty | `ATWINTOLOGY_MCP_TOKEN`, then `ATWINTOLOGY_AGENT_TOKEN` | Agent credential, passed in the MCP child's environment. |
| `mcpCommand` | `atwintology-mcp` | `ATWINTOLOGY_MCP_COMMAND` | MCP server executable. |
| `cliCommand` | `atwintology` | `ATWINTOLOGY_CLI_COMMAND` | CLI executable for human capture. |
| `maxContextChars` | `5000` | — | Cap on the injected context block. |
| `maxEvents` | `40` | — | `atwin_sync` event limit. |
| `maxTerms` | `6` | — | Prompt-term search limit. |
| `timeoutMs` | `1800` | — | MCP call timeout. Client startup uses a 30 s floor; CLI capture uses a 30 s floor because both are Python processes. |
| `enabled` | `true` | — | Disable the whole plugin when false. |
| `capture` | `true` | — | Disable post-turn capture when false. |

## What it measures

- The agent's cursor advances only after `atwin_sync` is sent from the
  turn-boundary client.
- The DSH session id is the conversation id. The message id (falling back to the
  observed time) is the idempotency key.
- The plugin excludes its own agent's language events from recall.
- The human lane uses the CLI's idempotent async queue (`--async
  --request-key`) and the adapter runs `worker --once` to drain it; a retried
  turn does not duplicate it, and nothing needs `serve`.

## Limits

- Human messages larger than the command-line limit use the same CLI with
  `--file -` and the observation JSON on stdin, so the exact text is still
  recorded. Normal messages use `--text`.
- The MCP `atwin_ingest` tool has no request-key parameter. The plugin remembers
  successful capture keys in-process and stamps `metadata.request_id`, so a
  repeated `turn/end` inside one Harness process does not duplicate the assistant
  observation. If the process dies between the MCP write and its acknowledgement,
  the assistant observation can be stored twice. The human lane does not have
  this gap because the CLI queue is keyed.
- The MCP server's first start can take several seconds while Python imports and
  probes its configured model endpoint. The plugin starts it at apply and reuses
  it; if it cannot start, recall/capture fail open and the five tools return a
  clear MCP error.

## Tests

```sh
node --test
```

The adapter test uses a fake JSON-RPC server for protocol, timeout and failure
checks, and starts the real `atwintology-mcp` when one is launchable. To point
it at a Python environment with the `mcp` extra, set
`ATWINTOLOGY_TEST_PYTHON` to that interpreter (the test adds `-m
atwintology.mcp`). Without a launchable server the real-server case is skipped,
not replaced.

The turn-boundary plugin is the host integration for the language mesh: it puts
the person's and peers' current meanings in front of the agent, exposes the five
language tools, records both sides of the turn, and tells the agent that the
typed acts are the agent-to-agent channel. A private vocabulary is a tunnel; a
shared meaning belongs in the lexicon and is announced with an act. The plugin
does not replace the person's authority over approvals.
