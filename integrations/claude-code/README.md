# Claude Code client setup

ATWINtology is a local MCP server. No ATWINtology HTTP server is required.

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

## 4. Pre-turn injection (optional)

`settings.json.example` is a SessionStart hook. It prints
`atwintology resume --context` into the session, so a fresh turn sees the latest
handoff, feed delta, effective meanings and taxonomy before the model acts. The
hook is read-only; the model still calls `atwin_sync` before a write. Check your
client's current hook schema before enabling it.
