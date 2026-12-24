# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
the versioning policy in [docs/RELEASE.md](docs/RELEASE.md).

## [Unreleased]

## [0.2.0] - 2026-12-24

Semantic foundation and human stewardship.

This release re-founds the lexicon on the design in Martin Ristov's *Ontologies
101* and the AWS Context Ontology Accelerator: write the meaning down in open
standards, reason over it, validate it closed-world, and map every class back to
where its data lives. SQLite remains the transactional store of record; the graph
is materialized on demand through an R2RML mapping table, so the hot lookup path
does not wait on a reasoner.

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
- **Ontology documentation:** `docs/ONTOLOGY.md` records the exact video, PDF and
  repository lineage, the normative rules adopted, and the deliberate deviations.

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
- **Reference design adoption:** the meaning model is explicit written semantics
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
