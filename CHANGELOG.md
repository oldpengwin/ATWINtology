# Changelog

## 0.1.0 — 2026-12-23

First public release.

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
