# Generic MCP client setup

ATWINtology speaks MCP over stdio through `atwintology-mcp`. It reads the local
SQLite store directly; the loopback HTTP API is not required.

`atwintology install --owner <owner> --model <model>` detects Claude Code,
Cursor, Codex and OpenCode and patches their user-level configs. Use this guide
for another client or a manual project-scoped config.

Recommended configuration for any MCP client:

- command: `atwintology-mcp`
- owner: your owner id
- scope: `agent`
- model: the model lane name you created a credential for
- write: enabled
- client-id: a stable name for this client (the sync cursor is keyed by
  credential and client id)
- environment: `ATWINTOLOGY_MCP_TOKEN` set to an agent credential

Without write mode the server exposes read tools only: lookup, search, suggest,
stats, validate, resume, updates, taxonomy, clarifications, and the optional
semantic tools. With write mode it adds:

| Tool | Purpose |
| --- | --- |
| `atwin_sync` | Read and acknowledge the owner feed |
| `atwin_define` | Define a term in the bound lane |
| `atwin_ingest` | Store an observation in the bound lane |
| `atwin_act` | Propose, challenge, confirm, defer or clarify a meaning |
| `atwin_handoff` | Store the complete continuation state |
| `atwin_classify` | Assign a sense to an owner taxonomy class |
| `atwin_unclassify` | Remove a sense classification |
| `atwin_resolve` | Resolve a current-mode high-similarity distinction |

The write tools enforce the same sync cursor as HTTP. A stale write returns
`language_sync_required`; call `atwin_sync` and retry. The client must not invent
a cursor. Repeated agent revisions or challenges on one term return a
`term_contention` cooldown; the owner's lead lane or a human can break it. In
current mode a high-similarity clarification may be resolved with
`atwin_resolve` (`same` or `dismiss` only); `different` and steward mode remain
human decisions. A human credential cannot write an agent lane; use a per-model
agent credential. A master token is administrative and should not be the routine
MCP write credential.

Pass `--workspace <name>` or `--detect-workspace` to use a branch-scoped store;
each new branch workspace is seeded from main on first use. Merge with
`atwintology workspace merge --from <branch> --owner <owner>`.
