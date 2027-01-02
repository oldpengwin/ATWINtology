# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
the versioning policy in [docs/RELEASE.md](docs/RELEASE.md).

## [Unreleased]

### Added

- **One-command agent setup.** `atwintology install` (alias `setup`) installs the
  skill and the always-loaded language rule, creates or reuses one scoped agent
  token, detects Claude Code, Cursor, Codex and OpenCode, and patches their
  user-level MCP configs. It wires the agent's own lane for read, define and act
  by default; `--read-only` keeps the attachment read-only. `--client`,
  `--dry-run` and `--rotate-token` are supported; the token is not printed.

- **Always-loaded language rule.** The installer writes the agent contract into
  `CLAUDE.md`, `AGENTS.md` and `.cursor/rules/atwintology.mdc`, including the
  agent-to-agent language acts. The shared `CLAUDE.md`/`AGENTS.md` files are
  merged without replacing existing instructions; the dedicated Cursor rule is
  written in place. `--read-only` installs a read-only rule that names no write
  tools. The agent therefore uses the shared lexicon in ordinary work rather
  than only when a task mentions it.

- **Agents share meaning without the website.** The DSH adapter now uses the
  local stdio MCP server for the agent path and the CLI for the human lane, so
  neither the web view nor the HTTP service must be open. Agents attach through
  the same MCP path as Claude Code, Cursor, Codex and OpenCode.

- **In-browser site guide.** The public site now has an ATWIN companion whose
  vector eyes follow the reader down the page, with #80b7ba scan lines and the
  basic blink, gaze, thinking, talking and happy motions. Opening it asks the
  repository its own questions: a checked-in chunk index supplies the context,
  the common repository questions answer directly from it, and other free-form
  questions load a small model (SmolLM2-360M via Transformers.js) into the tab
  after a one-time download. The generated answer is checked against the
  retrieved text; a contradiction, a failed load or an ungrounded answer falls
  back to the closest repository excerpts.

### Changed

- **The dashboard is an instrument, not a brochure.** View titles are plain
  labels; marketing ledes, explanatory asides and redundant empty-state prose are
  removed. Counts, controls, legends and state messages remain.

- **Surface terms follow the lane.** The human lane keeps a surface term when a
  word has no definition yet. An agent lane now grows from definitions only, so
  bulk agent traffic no longer turns every word into a provisional term. Use
  `--provisional` / `"provisional_terms": true` to override the lane default, or
  `--no-provisional` to suppress surface terms in the human lane.

- **The local viewer opens on the collated view.** A fresh viewer shows the
  combined human and agent meanings instead of starting on the human lane alone.

- **Batched worker writes.** The inbox worker now commits the SQL work for a prewarmed batch in one transaction instead of one transaction per ingest. Embedding cache rows are persisted in that same transaction, and a failed batch rolls back to the existing per-item retry path.

- **Local app refresh.** The ledger moves from the old amber/violet palette to
  the shared slate/teal instrument: Public Sans view titles, squared data type
  for counts and controls, a flat teal brand ring, a compact 232 px rail, and
  rounded 10-12 px controls and sheets. Word entries and definitions keep Libre
  Caslon. The sheet now floats, the map and table inherit the brighter signal,
  and the light theme has a teal day-ledger accent. Version label is v0.4.0.

## [0.4.0] - 2026-12-24

Autonomy guards for concurrent agents: stop a current-mode overwrite loop, keep
the language fresh between turns, harvest new terms without a separate reminder,
bound the clarification queue, and isolate branch work.

### Added

- **Term contention cooldown.** A per-owner, per-normalized-word guard counts
  recent agent revisions and challenges across all lanes. At the threshold a
  write or act gets `409 term_contention` with `retry_after_seconds`,
  `locked_until` and the optional `lead_model`; the cooldown backs off by
  incident and is capped at 24 hours. A per-owner lead lane
  (`atwintology lead --owner alice --model architect`) or a human write clears
  it. `ATWINTOLOGY_CONTENTION_THRESHOLD=0` disables the guard deliberately.
- **Mid-session delta hooks.** `atwintology-hook-delta` reads only the events
  after its own session cursor and prints a compact reference block. The Claude
  Code example installs it on `UserPromptSubmit` and `PreToolUse`; the
  `SessionStart` hook runs `atwintology resume --context` with
  `--detect-workspace`. It does not acknowledge the MCP cursor, so `atwin_sync`
  remains the write-gate step.
- **Automatic code harvest.** `atwintology harvest` scans bounded git diffs, the
  last commit, the commit message, a transcript or direct text with the
  configured local chat model. A deterministic inbox id makes the observation
  effect idempotent. `atwintology-hook-harvest` queues it in the background from
  a Claude Code `Stop` hook; a missing chat model skips instead of storing an
  empty observation.
- **Clarification policy.** Current mode auto-dismisses open questions older
  than `ATWINTOLOGY_CLARIFY_AUTO_EXPIRE_DAYS` (default 14) on the next queue or
  resume read, and records `clarification.dismissed`. An agent may resolve
  `same` or `dismiss` through `atwin_resolve` / `POST /clarifications/{id}` only
  at or above `ATWINTOLOGY_CLARIFY_AGENT_MIN` (default 0.97) with a current sync
  cursor; `different` and steward mode stay human. `atwin_clarifications` is
  the read tool.
- **Branch and worktree workspaces.** `ATWINTOLOGY_WORKSPACE` or
  `atwintology-mcp --detect-workspace` selects a separate store seeded from main
  on first use. Each workspace has a `base.json` snapshot marker.
  `atwintology workspace merge --from <branch> --owner <owner> --strategy skip`
  applies branch definition revisions to main and reports conflicts; `skip` is
  the default and does not overwrite a main sense that changed since the
  snapshot. Observations, approval baselines and taxonomy assignments are not
  transplanted.
- **`atwin_resolve` and `atwin_clarifications` MCP tools.** The read-only server
  gains the queue; write mode gains the current-mode high-similarity resolver.
  The 2.3 and 2.4 contracts are updated.
- **Schema v7.** Adds `term_contentions` and the language-event term/time index,
  with a v6→v7 migration.
- **Operations and client docs.** Hooks, lead lanes, contention, clarification
  policy, workspaces and merge are documented in the skill, MCP/API docs and the
  Claude Code, Cursor and generic client guides.

### Changed

- **Current mode is still latest-wins, but no longer unbounded.** Normal writes
  remain immediate; only repeated cross-agent changes on the same word enter a
  cooldown. The lead lane is a workflow tie-breaker, not an auth role.
- **MCP tool count.** Read-only servers now advertise 9 tools plus the optional
  semantic three; write servers add 8 write tools. The MCP goldens are pinned for
  the SDK 2.3 and 2.4 lines.
- **The client configs use branch workspaces.** Claude Code and Cursor configs
  include `--detect-workspace`; the hooks use the same branch detection.

## [0.3.0] - 2026-12-24

Agent-native alignment, optional semantics, and a headless-safe governance
default.

### Added

- **Optional semantic layer.** RDFLib, pyshacl and owlrl move to the `semantics`
  extra and load through `semantics_gate.py`. `ATWINTOLOGY_SEMANTICS=auto|on|off`
  controls it; the core lexicon, UI, CLI, MCP, taxonomy and handoff work without
  the extra, and the Semantics view/endpoints report the install command instead
  of failing. Approval still requires the layer because it records a validation
  receipt.
- **Current-mode governance.** `ATWINTOLOGY_GOVERNANCE=current` is the default: a
  newly written revision is effective immediately and approval is an optional
  pinned baseline. `steward` mode makes the approved revision effective and labels
  an unapproved meaning as a proposal. Read payloads expose
  `effective_definition`, `effective_status` and `effective_revision_id`.
- **MCP write mode.** `atwintology-mcp --write --scope agent --model <model>
  --client-id <client>` exposes `atwin_sync`, `atwin_define`, `atwin_ingest`,
  `atwin_act`, `atwin_handoff`, `atwin_classify` and `atwin_unclassify`. Every
  write tool enforces the same 409 cursor gate and lane rules as HTTP. The
  default MCP server remains read-only and needs no loopback HTTP server.
- **Headless async alignment.** `atwin_handoff`/`POST /handoff` stores a complete
  JSON continuation checkpoint whole or refuses it above 65,536 bytes; the feed
  announces it. `atwin_resume`/`GET /resume` returns the latest handoff, the
  post-handoff delta, current effective meanings, taxonomy and open
  clarifications. `atwintology resume --context` prints a prompt-ready block for
  a client SessionStart hook.
- **Taxonomy overlay.** Owner-scoped classes with parent links and many-to-many
  sense classification, exposed through the CLI, API, MCP and the word sheet. The
  grid draws shared-class ropes and the class hierarchy under the word labels, so
  close words can still take different paths. The taxonomy works without the
  semantic extra and is also materialized in the optional graph as
  `atw:TaxonomyClass`, `skos:broader` and `atw:inClass`.
- **Client configurations.** Claude Code, Cursor and generic MCP examples with
  agent credentials, rules and a SessionStart hook in `integrations/claude-code`,
  `integrations/cursor` and `integrations/generic-mcp`.
- **Schema v6.** Adds `handoffs`, `taxonomy_classes` and `sense_classes`, with a
  v5→v6 migration.

### Changed

- **Breaking: effective meaning without approval by default.** Agents now read
  the current revision in the default mode instead of treating every unapproved
  meaning as a proposal. Set `ATWINTOLOGY_GOVERNANCE=steward` to retain the
  approval-gated behavior. An agent credential still cannot approve; an approval
  remains an exact revision plus a validation receipt.
- **Breaking: the semantic dependencies are no longer required.** A base install
  no longer pulls RDFLib, pyshacl or owlrl, and the semantic tools are not
  advertised unless the extra is installed and enabled. Install
  `atwintology[semantics]` for the graph, validation, export and SPARQL.
- **MCP parity.** Read tools add `atwin_resume`, `atwin_updates` and
  `atwin_taxonomy`; read-only servers still expose no write tools. Semantic tools
  are conditional on the extra. The 2.3 and 2.4 goldens include the new tools.
- **Agent adapter.** The DSH adapter injects `effective_definition`/
  `effective_status` and carries handoff and taxonomy feed events.
- **Docs and site.** The approval copy, MCP docs, agent skill and site now
  describe current/steward modes, optional semantics, client setup, handoff and
  the taxonomy overlay.


## [0.2.0] - 2026-12-24

Semantic foundation and human stewardship.

This release re-founds the lexicon on an explicit written meaning layer: write the
meaning down in open standards, reason over it, validate it closed-world, and map
every class back to where its data lives. SQLite remains the transactional store
of record; the graph is materialized on demand through an R2RML mapping table, so
the hot lookup path does not wait on a reasoner.

### Added

- **Open-standards semantic layer:** a Turtle T-Box
  (`src/atwintology/ontology/atwintology.ttl`) with classes, RDFS kinds, OWL
  disjointness, inverse, functional, transitive and symmetric rules; SHACL shapes
  (`shapes.ttl`) with named rules for records, relationships, values and
  receipts; and an R2RML mapping generated from one Python mapping table
  (`semantics.py`).
- **Materialized A-Box:** SQLite rows become named RDF resources through the
  mapping, including inverse edges, derived `supersedes` chains,
  `equivalentTo`/`contrastsWith`, and an explicit occurrence/evidence scope.
  Dangling mapping references are counted and reported, never silently dropped.
- **OWL-RL and SHACL validation:** `ontology validate` runs both and returns
  `conforms`, SHACL results, inferred `owl:sameAs` warnings, disjointness
  contradictions, dangling references and a deterministic graph digest. OWL-RL
  is used as the reasoner; pyshacl is used for SHACL. Functional-property
  `owl:sameAs` inferences are reported and never used to merge terms or lanes.
- **Bounded SPARQL:** owner-scoped, read-only SELECT/ASK over the materialized
  graph in a separate process. Refuses SPARQL Update, SERVICE, FROM, REGEX and
  REPLACE, and unbounded property paths; caps characters, lines, triple patterns
  (64), rows (1,000), default rows (200) and wall time (30 s). The worker opens
  SQLite read-only and does not touch the write path.
- **Describe/export:** `ontology describe` returns classes, reused vocabularies,
  properties, mappings, SHACL rules and digests; export supports Turtle, N-Triples,
  RDF/XML and JSON-LD; `ontology mappings` prints the R2RML.
- **Human approval:** `sense_approvals` is the append-only decision log; a
  nullable `senses.approved_revision_id` pointer names the exact revision the
  steward approved. Human, agent, model, imported and surface definitions stay
  proposals until a human approves one exact revision. `approve`, `withdraw` and
  `approvals` work over the API, CLI and web UI. Approval
  binds the revision id and the validation digest; a later agent revision never
  moves the pointer and is shown as stale. Withdrawing clears the pointer. The
  validation gate rolls back the approval on any SHACL/OWL/dangling failure.
  Approval nodes in the graph carry `atw:validationDigest` and
  `atw:validationTriples`; SHACL requires both for a new approval, with the
  migration-grandfathered human definition as the one explicit exception.
- **Approval as a language event:** `sense.approved` and `sense.withdrawn` are
  emitted on the human lane (the steward's act) with the sense, revision,
  validation digest and approver in the payload (the target lane is named when it
  differs). An agent credential cannot approve.
- **Approved meanings surface everywhere:** lookup/detail, search and browse
  return `approved`, `approved_revision_id`, `approved_definition`,
  `approval_stale` and per-sense approval payloads; the DSH adapter prefers an
  approved definition and labels everything else a proposal. The lexicon, map and
  word-ledger UI show the state and let the human approve or withdraw.
- **Semantics web view:** on-demand SHACL/OWL check, class/rule/mapping tables,
  and a bounded SPARQL form, plus Turtle and R2RML downloads.
- **Ontology documentation:** `docs/ONTOLOGY.md` records the model, the rules and
  the deliberate deviations.

### Changed

- **Schema v5:** `senses` gains `approved_revision_id`, `approved_at` and
  `approved_by`; `sense_approvals` and the `v_sense_index` mapping view are added.
  The v4→v5 migration adds the columns/table/view and backfills an approval for
  existing human-lane definitions with a current revision, approver `migration`
  and note "Grandfathered from the human lane when approval became explicit."
  The migration is idempotent for already-migrated stores.
- **Dependencies:** rdflib, pyshacl and owlrl are now runtime dependencies; both
  MCP SDK goldens include the new semantic tools.
- **UI centering:** the rail adds Semantics, the lexicon table and map tooltip
  prefer approved definitions, and the word ledger exposes approval history and
  actions. The site and product copy now describe the written semantic layer.
- **Written meaning adoption:** the meaning model is explicit written semantics
  (RDF/RDFS/OWL plus SHACL), not an implicit continuous vector space. Vectors
  remain a retrieval index over written definitions and provenance.

### Fixed

- **SPARQL length bound:** the 16,000-character cap is now checked before
  trimming, so a whitespace-padded query cannot bypass it.
- **SPARQL pattern bound:** count the parsed BGP by the node name, not the Python
  class; the cap is 64, below the parser's recursion failure point.
- **Relation shape false positives:** the relation-to-axiom agreement SPARQL now
  requires two distinct related senses, so a two-value `relates` node no longer
  flags itself for every self-pair.
- **Fuzz policy:** `normalize_surface` is now tested as total-or-refuses, matching
  the centralized C0/C1/DEL control-character policy.
- **Validation cost:** the reverse revision-ownership checks now target
  `Definition` nodes instead of being evaluated per `Sense`; the check is
  equivalent and owner-wide validation is materially faster. The browser check
  is on demand, not on page load.
- **Migration resilience:** the v4→v5 migration checks for existing columns,
  tables, indexes and the view before creating them, and only backfills when the
  approval log is genuinely new.
- **Review blockers:** the earlier five hardening commits are included: worker
  transaction fencing and read-only MCP reads, backup receipts and staged fsync
  restore, HTTP framing/body/request-target guards, the centralized C0/C1/DEL
  input policy with aligned MCP bounds, and the CI matrix with the release gate.

## [0.1.1] - 2026-12-23

Hardening patch.

### Added

- **MCP contract parity:** golden tool-schema fixtures for both supported MCP
  SDK lines pin the five read-only tools, and parity tests cover HTTP/MCP lookup
  and search inputs (bounds, Unicode, SQL-like text, control characters) and the
  `atwin_validate` note path.
- **CI and supply-chain gates:** CodeQL for Python and JavaScript/TypeScript;
  `npm audit --audit-level=high` for `tests/ui` and
  `integrations/dsh-atwintology`; two Atheris fuzz targets (`tokenize`, `api`);
  a 70% coverage floor in the `mcp` job; and the 14-context required-check set.
  Dependabot covers the hash-pinned pip CI requirements and the DSH
  integration's npm lockfile.
- **Recovery and resource tests:** worker recovery is exercised with a real
  process kill mid-transaction; backup/restore tests compare full content
  snapshots and reject a corrupted snapshot; resource-bound tests cover exact
  body and text limits, page bounds, candidate-pool caps, and observation
  limits.

### Changed

- **MCP read behavior:** `atwin_search` accepts the HTTP page bounds (`limit` up
  to 200, `offset` up to 100,000).
- **Documentation:** the read-only MCP server is the canonical agent read path,
  the MCP trust boundary is in the threat model, and the SemVer, deprecation,
  changelog, and release policy is published. The packaged agent skill mirrors
  the repository skill.

### Fixed

- **API parser hardening:** non-ASCII and over-long numeric path ids return 404;
  malformed request targets are answered 400 or 404 and logged without escaping
  the handler; search queries containing NUL or other control characters are
  refused.
- **Release verification:** the release workflow verifies every artifact's
  attestation and updates an existing release idempotently.

### Security

- **Release supply chain:** the release workflow generates an SPDX JSON SBOM
  with syft at `dist/atwintology.spdx.json` before attestation, so it is signed
  and attached with the sdist and wheel. The `protect-release-tags` ruleset (id
  30364592) protects `refs/tags/v*` against deletion and non-fast-forward
  updates.

## [0.1.0] - 2026-12-23

First public release. This section predates the category and `Unreleased`
policy in [docs/RELEASE.md](docs/RELEASE.md); its original wording and grouping
are retained.

- **Read-only MCP attachment (stdio):** `atwintology-mcp` binds one owner and
  default lane, re-authenticates on every call, and exposes lookup, search,
  suggest, stats, and a no-write language-act grammar check on the same engine
  as HTTP. Lane/owner parity, revocation, structured grammar issues, and a real
  stdio handshake are covered by tests.
- **Worker recovery:** lease expiry/fencing, the stale-retry lease-token bug,
  exhaustion, requeue limits, and batch chunk-boundary recovery are covered by
  real-SQLite tests.
- **Security hardening:** missing/uninitialized backups fail closed, backup-to-
  self and missing sources are refused, provider URL secrets are redacted from
  diagnostics, and non-ASCII bearer tokens return 401 instead of 500.
- **CI and supply chain:** ruff, mypy, bandit, Hypothesis fuzzing, hash-pinned
  uv sync, `pip-audit` CVE scanning, Dependabot, pinned actions, and branch
  protection requiring the checks.
- **Release engineering:** tag-driven builds, a tag/version check, GitHub/
  Sigstore artifact provenance attestations, a GitHub release with the sdist
  and wheel, and `gh attestation verify`.

- A local-first, single-file lexicon: timestamped observations, definition
  revisions, multiple senses, provenance, use-frequency trends, and a growing
  semantic grid.
- Separate human and per-model agent lanes with a read-only collated view, plus
  scoped credentials and owner isolation.
- Hybrid retrieval over FTS5 and local embeddings, concept-first translation,
  and a person-resolved clarification queue.
- The agent language mesh: an owner-scoped append-only event feed, per-credential
  cursors, typed acts grounded in terms and senses, and a strict read-before-write
  gate. A stale write is refused with `409 language_sync_required`.
- A DeepSeek Harness Cordis adapter that recalls the language delta before the
  model request, captures both sides of a completed turn through the durable
  queue, and exposes look, search, sync, define, and act tools.
- Security hardening: request-body boundaries and OPTIONS host/origin checks,
  credential-bound definition and observation provenance, revocation checks
  inside write transactions, synthetic-owner reset guards, model-gateway
  redirect refusal and response validation, pinned CI actions, and hash-pinned
  Python CI dependencies.
- An editorial GitHub Pages site and a README led by the record, the map, and
  the mesh.

[Unreleased]: https://github.com/oldpengwin/ATWINtology/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/oldpengwin/ATWINtology/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/oldpengwin/ATWINtology/releases/tag/v0.1.1
[0.1.0]: https://github.com/oldpengwin/ATWINtology/releases/tag/v0.1.0
