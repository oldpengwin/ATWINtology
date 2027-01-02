# Cursor setup

Cursor can run ATWINtology as a stdio MCP server. No ATWINtology HTTP server is
required.

## Fast path

```sh
atwintology install --owner alice --model cursor-agent
```

This writes `./atwintology/SKILL.md`, installs the always-loaded rule in
`.cursor/rules/atwintology.mdc`, creates or reuses the scoped agent token, and
patches the user-scope `~/.cursor/mcp.json`. It wires the agent's own lane for
read, define and act by default; add `--read-only` to keep it read-only. The
manual project-scope setup follows.

1. Create an agent credential for the lane named in the config:

   ```powershell
   atwintology token create --owner alice --kind agent --model cursor-agent --label "Cursor"
   ```

2. Copy `mcp.json.example` to `.cursor/mcp.json` and put the token in
   `ATWINTOLOGY_MCP_TOKEN`.

3. Copy `atwintology.mdc` to `.cursor/rules/atwintology.mdc`. It tells the model
   to call `atwin_resume` at the start, `atwin_sync` before writes, and
   `atwin_handoff` when it stops.

`--write` exposes the write tools. Without it the server is read-only.
`--scope agent --model cursor-agent` fixes the writable lane; the service rejects
a write from an agent credential into another lane or model.

The config includes `--detect-workspace`, so each git branch uses its own store
seeded from `main`; merge a branch with
`atwintology workspace merge --from <branch> --owner alice`. The rule also covers
`atwin_clarifications` / `atwin_resolve` (current mode, high-similarity pairs
only) and the `term_contention` cooldown.
