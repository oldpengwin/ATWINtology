# Claude Code client setup

ATWINtology is a local MCP server. No ATWINtology HTTP server is required.

## Fast path

```sh
atwintology install --owner alice --model claude-sonnet
```

This writes `./atwintology/SKILL.md`, installs the always-loaded rule in
`CLAUDE.md`, creates or reuses the scoped agent token, and patches the user-scope
`~/.claude.json`. It wires the agent's own lane for read, define and act by
default; add `--read-only` to keep it read-only. The manual project-scope setup
follows.

## 1. Create an agent credential

The credential is bound to one model lane. A human credential cannot write an
agent lane, and an agent credential cannot approve a definition.

```powershell
atwintology token create --owner alice --kind agent --model claude-sonnet --label "Claude Code"
```

Put the returned token in `ATWINTOLOGY_MCP_TOKEN`.

## 2. Register the MCP server

Copy `mcp.json.example` to `.mcp.json` in the project and replace the placeholder
token. The server runs over stdio and reads the same SQLite store as the CLI.

`--write` exposes the write tools; without it the server is read-only.
`--scope agent --model claude-sonnet` fixes the lane the server can write.
`--client-id claude-code` names the cursor row used by `atwin_sync`.

## 3. Give the model its operating rules

Add the text from `CLAUDE.md` to the project instructions. It tells the model to
call `atwin_resume` at session start, `atwin_sync` before a write, and
`atwin_handoff` before stopping. The server instructions carry the same contract.

## 4. Session and mid-session hooks

`settings.json.example` has four hook entries:

- `SessionStart` runs `atwintology resume --context` with `--detect-workspace`,
  so a fresh context sees the latest handoff, feed delta, effective meanings,
  taxonomy and open distinctions.
- `UserPromptSubmit` and `PreToolUse` run `atwintology-hook-delta`; it emits
  `hookSpecificOutput.additionalContext` containing only the language-feed delta
  since that session's previous hook call, so Claude reads it as context rather
  than as a chat message. It keeps
  its cursor in `ATWIN_HOOK_STATE_DIR` (default `<home>/hooks`), keyed by
  owner, workspace and session id. A read-only delta does not replace
  `atwin_sync`; the model still calls it before a write.
- `Stop` runs `atwintology-hook-harvest`; it launches a background
  `atwintology harvest --git --transcript` and logs to
  `<home>/hooks/harvest.log`. This is opt-in automatic extraction of
  project diffs, the last commit and the transcript with the configured local
  model. It is idempotent by content.

Change the `--owner` and `--model` placeholders in the hook commands to match the
credential and MCP lane. The hook commands are console scripts installed by the
`atwintology` package. Check your client's current hook schema before enabling
them. If a hook is unavailable it writes a one-line stderr warning; the coding
turn continues.

## 5. Branch workspaces

The MCP example includes `--detect-workspace`. Each git branch gets a separate
store under the ATWINtology home, seeded from `main` on first use, so an
experimental definition does not leak into main. Merge deliberate branch
definitions with:

```powershell
atwintology workspace merge --from feat/oauth --owner alice --strategy skip
```

`skip` (default) refuses to overwrite a sense that changed in main since the
snapshot; `overwrite` is explicit. Merge records a new revision in main naming
the source workspace. Observations and taxonomy assignments are not merged. The
CLI `resume`, `updates` and `harvest` commands accept `--detect-workspace`, or
set `ATWINTOLOGY_WORKSPACE`.
