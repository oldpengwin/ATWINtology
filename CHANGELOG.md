# Changelog

## 0.1.0 — 2026-12-23

First public release.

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
