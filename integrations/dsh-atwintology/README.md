# ATWINtology for the DeepSeek Harness

A Cordis plugin that puts the lexicon at the **turn boundary**, where a skill
cannot:

- **Before a model request** (`system-prompt/assemble`) it reads the agent's
  language delta, loads the current meanings for terms relevant to the prompt,
  injects a bounded block as untrusted reference data, and then acknowledges the
  cursor. The block prefers an `approved_definition`; a current revision without
  an approval is labelled a proposal, and a newer revision after approval is
  labelled as not approved. Approval itself is a human action in the UI, CLI or
  HTTP API; the plugin does not expose an approval tool.
- **At the end of a completed turn** (`session/event`) it captures the exact
  human and assistant text through the async ingest queue. The human credential
  records the person's lane; the agent credential records its own lane and keeps
  the read cursor.
- It is **fail-open**: a missing or slow service never blocks the agent.

The plugin also registers five model-callable tools:

| Tool | Use |
| --- | --- |
| `atwintology_look` | Read one term's senses, provenance, revisions, and use history. |
| `atwintology_search` | Find terms by query. |
| `atwintology_sync` | Read and acknowledge the owner's language delta. |
| `atwintology_define` | Write a new or revised meaning to this agent's lane. |
| `atwintology_act` | Send a typed act (`propose`, `challenge`, `confirm`, `defer`, `clarify`). |

`atwintology_define` and `atwintology_act` re-read and acknowledge the feed
after a successful write, and return the fresh language context in the tool
result. That keeps the next write and the turn-end capture from starting on a
stale cursor. The 409 gate is still the server's; the tools do not bypass it,
and a refused call returns the server's error to the model.

The plugin holds the two credentials because one agent credential cannot and
must not write the human lane. The server still enforces the strict
read-before-write cursor gate on the agent's writes.

## Install in a DSH profile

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

Then install the link and add the config to the profile's `cordis.patch.yml`:

```yaml
- id: atwintology-mesh
  name: '@local/atwintology-mesh'
  config:
    owner: frost
    agentModel: deepseek-flash
    clientId: dsh-web
    baseUrl: http://127.0.0.1:8755/api/v1
    humanToken: atl_h_...
    agentToken: atl_a_...
```

The two credentials are scoped credentials from `atwintology token create`.
Do not put the master token in the plugin.

Restart the Harness after changing the profile. Verify the plugin by asking a
question; the DSH log line `[atwintology]` reports recall/capture failures and
the ATWINtology `/language/agents` route shows the cursor advancing.

## What it measures

- The agent's cursor advances only after a context block is assembled.
- The DSH session id is the conversation id; the message id is the idempotency
  key, so a retry does not duplicate an ingest.
- The plugin excludes its own agent's language events from recall.

The current host integration is deliberately narrow: it puts the person's
current meanings in front of the agent and records both sides of the turn. It
does not replace the host's message bus.
