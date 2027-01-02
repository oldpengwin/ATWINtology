# OpenCode setup

OpenCode runs ATWINtology as a local stdio MCP server under `mcp.servers`.
The global config is `~/.config/opencode/opencode.jsonc` or `opencode.json`.

## Fast path

Install the skill, create the token and patch the detected clients:

```sh
atwintology install --owner alice --model opencode --client opencode
```

This writes `./atwintology/SKILL.md`, installs the always-loaded rule in
`AGENTS.md`, creates or reuses the token and merges the server into the global
OpenCode config. It wires the agent's own lane for read, define and act by
default; add `--read-only` to keep it read-only.
The installer preserves comments and other servers in a JSONC file.

## Manual setup

Create an agent credential:

```sh
atwintology token create --owner alice --kind agent --model opencode --label "OpenCode"
```

Copy the `mcp.servers.atwintology` block from `opencode.jsonc.example` into your
global OpenCode config and replace the placeholder token. OpenCode V2 expects
the server table under `mcp.servers`; do not place `atwintology` directly under
`mcp`.

`--write` exposes the write tools. Without it the server is read-only. The
`--scope agent --model opencode` arguments bind the writable lane, and
`--client-id opencode` names the sync cursor row.

The command includes `--detect-workspace`, so each git branch uses its own store
seeded from main. Merge deliberate branch definitions with
`atwintology workspace merge --from <branch> --owner alice`.
