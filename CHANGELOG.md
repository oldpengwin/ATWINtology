# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
the versioning policy in [docs/RELEASE.md](docs/RELEASE.md).

## [Unreleased]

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

[Unreleased]: https://github.com/oldpengwin/ATWINtology/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/oldpengwin/ATWINtology/releases/tag/v0.1.1
[0.1.0]: https://github.com/oldpengwin/ATWINtology/releases/tag/v0.1.0
