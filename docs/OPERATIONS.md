# Operations

`ATWINTOLOGY_SEMANTICS=auto|on|off` controls the optional semantic layer;
`ATWINTOLOGY_GOVERNANCE=current|steward` controls the default meaning. The core
service works with `ATWINTOLOGY_SEMANTICS=off` and without the `semantics` extra;
approval requires the layer.

## Autonomy guards and workspaces

- `ATWINTOLOGY_CONTENTION_THRESHOLD` (default 4), `ATWINTOLOGY_CONTENTION_WINDOW`
  (seconds, default 600) and `ATWINTOLOGY_CONTENTION_COOLDOWN` (seconds, default
  900) govern the term cooldown. `ATWINTOLOGY_LEAD_MODEL` is the global default
  lead lane; `atwintology lead --owner <owner> --model <model>` is the per-owner
  override. A human write or lead write clears the cooldown. The guard is shared
  across all lanes of an owner and across the whole word, not one sense.
- `ATWINTOLOGY_CLARIFY_AUTO_EXPIRE_DAYS` (default 14; `0` disables) controls
  current-mode stale-question expiry. `ATWINTOLOGY_CLARIFY_AGENT_MIN` (default
  0.97) is the threshold for agent `same`/`dismiss` resolution. Both are read
  when the queue or a resume runs.
- `ATWINTOLOGY_WORKSPACE` selects a branch/worktree store, or
  `atwintology-mcp --detect-workspace` / the hook entry points detect the git
  branch. `ATWINTOLOGY_DB` is a single explicit store and cannot be combined with
  a non-main workspace; set one or the other, not both. `atwintology workspace list` shows stores. A new branch store is a
  snapshot of main, including a `base.json` manifest. Merge with
  `atwintology workspace merge --from <branch> --owner <owner> --strategy skip`;
  `skip` is the safe default. Back up each workspace database separately: the
  normal backup command copies one store, not the whole `workspaces` tree.
- The Claude Code hook examples (`atwintology-hook-delta`,
  `atwintology-hook-harvest`) use the same home/workspace as the MCP process.
  `ATWIN_HOOK_STATE_DIR` relocates their cursors and logs. A failed hook reports
  a one-line stderr warning and does not block the coding turn.
- `atwintology doctor` reports the selected workspace, the effective lead lane
  for `--owner` (default `me`), contention policy, clarification policy and the
  semantic layer state.

## Backup drill

Take a backup with the SQLite online backup API:

```powershell
atwintology backup C:\backups\atwintology-20261223.db
```

The command refuses a missing, uninitialized, or unsupported store rather than
creating an empty database and reporting a successful backup.

Run the restore drill before relying on a backup:

```powershell
python scripts/backup_drill.py --work-dir .atwintology-drill
```

The drill seeds an isolated store, creates a backup, restores it into a fresh
home, and verifies `PRAGMA integrity_check`, schema version, row counts, seed
content, and the credential hash. It also confirms that a missing source, an
empty/uninitialized source, a missing backup, and a corrupt backup are refused
instead of producing an empty store. Standard output is a single JSON object;
`ok` is `true` only when every check passes. The process exits `0` on success
and `1` on any failed check.

To restore manually, stop the service, validate the backup file, and install it
as `ATWINtology`'s `lexicon.db` in a **fresh** home; never overwrite a live
database in place. The drill's `validate_backup()` and `restore_backup()` are
the reference implementation, and they refuse existing restore targets rather
than merging or replacing data.

Backups are full copies of the store, including credential hashes, observation
text, and metadata. Protect and expire them like the primary database. Restoring
an older backup also restores its credential rows and their revocation state;
re-check credentials after a restore.

## Secret rotation

- **Master token (`ATWINTOLOGY_TOKEN`)**: generate a new random value, update
  the environment or service definition, and restart the process. The old
  master token is rejected once the new configuration is loaded. It is not
  stored in the database or diagnostics, so no database rewrite is needed.
- **Scoped credentials (`atl_a_…` / `atl_h_…`)**: list them with
  `atwintology token list --owner <owner> --json`, then revoke the old id with
  `atwintology token revoke <credential-id>`. Revocation is checked on every
  authenticated request. The plaintext token is shown only at creation and
  cannot be recovered; create a replacement and distribute it out of band.
- **Model endpoint key (`ATWINTOLOGY_OPENAI_KEY`)**: update the environment and
  restart the process. It is never written to the database or returned by
  status/doctor diagnostics.
- **Endpoint URLs**: a URL containing embedded credentials or a secret query
  parameter is accepted for the provider call, but diagnostics show the same
  URL without userinfo, query, or fragment. Rotate any credential that has ever
  been stored in a URL and move it to `ATWINTOLOGY_OPENAI_KEY`.

## Static gates, dependency audit, and release

- `uv run --extra mcp --extra semantics --extra dev ruff check src tests`
- `uv run --extra mcp --extra semantics --extra dev mypy src/atwintology`
- `uv run --extra mcp --extra semantics --extra dev bandit -c pyproject.toml -r src/atwintology -q`
- `uv lock --check`
- `uv export --frozen --no-emit-project --extra mcp --extra semantics --extra dev --format requirements-txt --output-file requirements-audit.txt`
- `uv run --extra mcp --extra semantics --extra dev pip-audit --strict -r requirements-audit.txt`
- `uv run --extra mcp --extra semantics --extra dev pytest tests/test_fuzz.py -q`

The CI runs these gates and requires the checks on `main`. A release is a tag;
the workflow tests the tagged commit, builds the sdist/wheel, creates
GitHub/Sigstore build-provenance attestations, and attaches the artifacts to a
GitHub release. It does not publish to PyPI. See
[RELEASE.md](RELEASE.md) for the tag flow and verification commands.
