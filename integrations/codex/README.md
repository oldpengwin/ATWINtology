# Codex setup

Codex runs ATWINtology as a stdio MCP server. The client reads its MCP config
from `~/.codex/config.toml`; set `CODEX_HOME` to move that directory.

## Fast path

Install the skill, create the token and patch the detected clients:

```sh
atwintology install --owner alice --model codex --client codex
```

This writes `./atwintology/SKILL.md`, installs the always-loaded rule in
`AGENTS.md`, creates or reuses the token and updates
`[mcp_servers.atwintology]` in `~/.codex/config.toml`. It wires the agent's own
lane for read, define and act by default; add `--read-only` to keep it
read-only.

## Manual setup

Create an agent credential:

```sh
atwintology token create --owner alice --kind agent --model codex --label "Codex"
```

Copy the table from `config.toml.example` into `~/.codex/config.toml` and
replace the placeholder token. The section name is `[mcp_servers.atwintology]`.

`--write` exposes the write tools. Without it the server is read-only. The
`--scope agent --model codex` arguments bind the writable lane, and
`--client-id codex` names the sync cursor row.

The config includes `--detect-workspace`, so each git branch uses its own store
seeded from main. Merge deliberate branch definitions with
`atwintology workspace merge --from <branch> --owner alice`.
