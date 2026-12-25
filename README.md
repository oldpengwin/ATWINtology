<p align="center">
  <a href="https://oldpengwin.github.io/ATWINtology/">
    <img src="docs/assets/hero-header.svg" alt="ATWINtology — Local-first shared lexicon for coding agents and humans" width="100%">
  </a>
</p>

<p align="center">
  <a href="https://oldpengwin.github.io/ATWINtology/"><strong>Live Site</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="#quickstart">Quickstart</a>
  &nbsp;&middot;&nbsp;
  <a href="#how-it-works">Protocol</a>
  &nbsp;&middot;&nbsp;
  <a href="#measured-performance">Benchmarks</a>
  &nbsp;&middot;&nbsp;
  <a href="docs/API.md">API</a>
  &nbsp;&middot;&nbsp;
  <a href="docs/ONTOLOGY.md">Ontology</a>
  &nbsp;&middot;&nbsp;
  <a href="skill/SKILL.md">Agent Skill</a>
  &nbsp;&middot;&nbsp;
  <a href="docs/LANGUAGE_MESH.md">Language Mesh</a>
  &nbsp;&middot;&nbsp;
  <a href="docs/MCP.md">MCP</a>
</p>

<p align="center">
  <a href="https://github.com/oldpengwin/ATWINtology/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/oldpengwin/ATWINtology/ci.yml?branch=main&style=flat-square&label=ci&color=0087bd&labelColor=0d121a" alt="CI status"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.10%2B-6a66a3?style=flat-square&labelColor=0d121a" alt="Python 3.10+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-542e71?style=flat-square&labelColor=0d121a" alt="MIT License"></a>
</p>

---

When multiple coding agents work on the same repository, they attach different operational definitions to loaded words like `safe`, `ship`, `clean`, `trace`, and `done`. Passive docs and opt-in wikis fail because agents skip them and keep writing.

**ATWINtology** puts the shared definition in the agent's path:
- **Pre-turn delta injection** supplies the effective definitions before each model call. Current mode makes the latest revision effective immediately; steward mode uses the approved baseline and labels an unapproved meaning as a proposal.
- **Server-enforced `409` sync gate** refuses writes from agents operating on a stale cursor (`23 µs` check).
- **Autonomy guards** stop a two-agent overwrite loop (per-word contention cooldown with a lead-lane break), bound the clarification queue with current-mode auto-expiry and high-similarity resolution, and isolate branch work in separate stores.
- **Isolated write lanes** separate `human:<owner>` from `agent:<owner>:<model>` so agents cannot overwrite human definitions.
- **Optional written semantics** express the meaning as open-standard RDF, RDFS, OWL-RL, SHACL and R2RML over SQLite. A human can pin an exact revision as an optional baseline; an agent credential cannot approve.
- **Zero-build local stack** — Python service, CLI, bundled browser UI, and one SQLite WAL store per workspace with no cloud account or telemetry.

---

## The semantic foundation

The meaning layer is optional; the lexicon, MCP server, CLI, UI, sync gate, taxonomy and handoff work without RDFLib, OWL-RL or pyshacl. Install the semantic extra when you want the graph. The meaning layer is explicit: write the facts, kinds and rules in open standards; check the data closed-world; map the classes back to where the data lives; and keep a human in control when a governed baseline is wanted.

- **RDF facts, RDFS kinds, OWL rules, SHACL checks, R2RML mappings.** The T-Box is [`atwintology.ttl`](src/atwintology/ontology/atwintology.ttl); the checks are [`shapes.ttl`](src/atwintology/ontology/shapes.ttl); the mapping is generated from one table in [`semantics.py`](src/atwintology/semantics.py) and pinned by a test.
- **The graph is materialized from SQLite on demand.** The store of record stays the single WAL file; the A-Box is not copied into a graph store. The mapping turns definitions, revisions, evidence, relations, approvals and language acts into named resources; taxonomy classes are added from the same store.
- **Approval is an optional baseline.** Current mode (`ATWINTOLOGY_GOVERNANCE=current`, the default) makes the latest revision effective immediately, so a headless agent is never stuck in proposal limbo. Steward mode (`ATWINTOLOGY_GOVERNANCE=steward`) keeps the approved revision effective and labels an unapproved meaning as a proposal. Approval validates the focus neighbourhood and records the receipt; an agent credential cannot approve. The approval log is append-only; a later agent revision never moves the approved pointer.
- **The checks run both ways.** SHACL reports what the data does not satisfy; OWL-RL adds what follows, including `owl:sameAs` from functional properties, which is reported and never used to merge terms. `atwintology ontology validate` returns the whole report and a graph digest.
- **The semantic tools are read-only and owner-scoped.** Describe, validate, export Turtle/N-Triples/RDF-XML/JSON-LD, print the R2RML, and run a bounded SELECT/ASK query in a separate process. SPARQL Update, `SERVICE`, `FROM`, `REGEX`, `REPLACE` and unbounded paths are refused.

```sh
atwintology ontology validate --owner alex --json
atwintology ontology export --owner alex --format turtle --output atw.ttl
atwintology ontology query --owner alex \
  --query "SELECT ?sense ?definition WHERE { ?sense a atw:Sense ; skos:definition ?definition }"
```

The full model, the rules and the deliberate deviations are in [docs/ONTOLOGY.md](docs/ONTOLOGY.md). Use the **Semantics** view in the browser to run the SHACL/OWL check, read the classes and mapping, and query the graph with the bounded SPARQL form. Without the semantic extra, the Semantics view reports the install command and the rest of the product keeps working.

## Claude, Cursor and any MCP client

`atwintology-mcp` is a stdio MCP server over the same store. It is read-only by default; `--write --scope agent --model <model>` exposes the agent-lane write tools. No ATWINtology HTTP server is required.

- Start a turn with `atwin_resume`: it returns the latest handoff, the feed delta, current effective meanings, the taxonomy and open clarifications.
- `atwin_sync` reads and acknowledges the cursor. A write without a current cursor returns `language_sync_required`; sync and retry.
- `atwin_define`, `atwin_ingest`, `atwin_act`, `atwin_classify`, `atwin_unclassify`, `atwin_resolve` and `atwin_handoff` use the same lane and sync rules as HTTP.
- A leaving agent calls `atwin_handoff` with the complete continuation state (stored whole or refused above 65,536 bytes). A new agent calls `atwin_resume`; this is the end-to-end handoff path.
- `atwin_clarifications` reads the distinction queue. In current mode an agent may resolve a high-similarity pair as `same` or `dismiss`; `different` and steward mode remain human decisions, and stale current-mode questions auto-expire with a feed event.
- Repeated agent revisions or challenges on one word return `term_contention` and a cooldown. A configured lead lane (`atwintology lead --owner alice --model architect`) or a human write breaks it. This makes a two-agent overwrite loop stop without turning ordinary current-mode writes into a human gate.
- Client configs, rules and the SessionStart, UserPromptSubmit, PreToolUse and Stop hook examples are in [integrations/claude-code](integrations/claude-code/README.md) and [integrations/cursor](integrations/cursor/README.md). Any other client can use [integrations/generic-mcp](integrations/generic-mcp/README.md). The delta hooks run between turns; the Stop hook can queue bounded, idempotent code/transcript harvest.

```sh
python -m pip install -e ".[mcp,semantics]"
atwintology token create --owner alice --kind agent --model claude-sonnet --label "Claude Code"
atwintology-mcp --owner alice --scope agent --model claude-sonnet --write --client-id claude-code
```

The client uses its own agent credential in `ATWINTOLOGY_MCP_TOKEN`; a human credential cannot write the agent lane, and an agent credential cannot approve a definition. `atwintology resume --owner alice --scope collated --context --detect-workspace` prints the prompt-ready block for a SessionStart hook. `atwintology-hook-delta` injects only new feed events between turns, without acknowledging the MCP cursor.

## Branch workspaces

`ATWINTOLOGY_WORKSPACE` or `atwintology-mcp --detect-workspace` selects a branch-scoped store. It starts as a snapshot of main, so a feature-branch experiment cannot leak into main while agents are working. Merge the branch's definition revisions deliberately:

```sh
atwintology workspace merge --from feat/oauth --owner alice --strategy skip
```

`skip` is the default and leaves a sense that main changed since the snapshot; `overwrite` is explicit. The merge applies new revisions to main and reports skipped conflicts. Observations, approvals and taxonomy assignments stay in their own store. The Claude Code and Cursor configs include `--detect-workspace`. `ATWINTOLOGY_DB` is a single explicit store and cannot be combined with a non-main workspace.

## Taxonomy overlay

A word can be close to another word in meaning space and still take a different path through the shared hierarchy. The taxonomy is an owner-scoped class graph (classes can have parents; a sense can belong to more than one class). The Map view draws shared-class ropes and the class hierarchy over the grid.

```sh
atwintology taxonomy add Animal --owner alice
atwintology taxonomy add Mammal --owner alice --parent Animal
atwintology taxonomy add Fish --owner alice --parent Animal
atwintology taxonomy assign --owner alice --term dolphin --class Mammal
atwintology taxonomy assign --owner alice --term fish --class Fish
```

Dolphin and fish can sit near one another on the grid; the ropes show connected classes, not merely proximity. The taxonomy works without the semantic extra and also appears in the optional graph as `atw:TaxonomyClass` and `atw:inClass`.

---

## Same migration. Twice.

Prompt: *"Make the migration safe."* (steward mode: a human-pinned baseline is the effective meaning.)

| | Without ATWINtology | With ATWINtology |
| --- | --- | --- |
| **Definitions of `safe`** | **3 private:** `you` mean *covered by tests*, `atlas` means *reversible*, `other` means *no data loss* | **1 approved revision (`#414`):** *reversible, zero data loss, covered by tests* |
| **What happens** | `atlas` drops a legacy column assuming rollback exists; `other` skips rollback and tests assuming row counts are enough | `atlas` proposes `#412`; `other`'s write from cursor `0` is refused with `409`; `other` syncs, challenges (`#413`), and you approve `#414` |
| **Outcome** | Stale writes land · tests skipped · broken migration | **0 stale writes** · human constraint preserved · migration green |

<p align="center">
  <a href="https://oldpengwin.github.io/ATWINtology/#two-runs">
    <img src="docs/assets/overview.png" alt="ATWINtology interactive two-run comparison" width="100%">
  </a>
</p>

---

## How it works

### 1. Inject a bounded delta before the turn
The host adapter reads the owner's feed and injects the effective definitions (current mode by default; steward mode uses the approved baseline), without linguistic metadata bloat:

```text
# injected before turn (cursor 414)
safe: reversible, zero data loss, covered by tests (current · #414)
ship: CI green, changelog updated, tagged release (current · #398)
```

### 2. Refuse stale writes at the boundary (`409`)
Any agent writing from an outdated cursor is stopped before the mutation commits:

```json
HTTP/1.1 409 Conflict
{
  "error": "language_sync_required",
  "agent_cursor": 0,
  "latest_seq": 412,
  "sync": "/api/v1/language/updates"
}
```

The agent fetches the delta, acknowledges cursor `412`, and either writes or emits a typed act (`propose`, `challenge`, `confirm`, `defer`, `clarify`) grounded in that term or sense.

### 3. Keep history, surface drift, let humans resolve conflicts
- **Revision ledger & 30-day timeline:** Every use is timestamped; every revision retains provenance and source lane.
- **Clarification queue:** Near-duplicate terms (e.g., `roaming` vs. `wandering`) ask the human *same* or *different* instead of silently merging.
- **Hybrid retrieval:** SQLite FTS5 lexical search fused with local embeddings via reciprocal-rank fusion (RRF).
- **Semantic plate:** Current definitions project via PCA onto a growing grid (`1×1 → 1×2 → 2×2 → 3×2 → 3×3 → 4×4 → …`) that reflows when meaning shifts.

---

## Measured performance

Measured locally on Ryzen 9 3950X, Windows 11, Python 3.13.5, `hash-256` embedder, single SQLite WAL file (2,000 terms / 8,000 uses). Full methodology and ceilings are in [benchmarks/README.md](benchmarks/README.md) and [docs/PERFORMANCE.md](docs/PERFORMANCE.md).

| Operation | Measured | Notes |
| --- | --- | --- |
| Strict `409` sync gate check | **23 µs** | Keyset lookup on `(owner_id, seq)` |
| Async write-behind enqueue | **0.14–0.23 ms** | Producer wait vs. ~2.6 ms direct ingest |
| Language feed page (100 events) | **~1 ms** | Keyset-paginated with payload parsing |
| Warm hybrid search (FTS5 + RRF) | **16–20 ms** | Incremental vector index over 2,000 terms |
| Semantic grid projection (PCA) | **0.19–0.24 s** | Computed on demand, off the write path |
| Storage / memory footprint | **17 MB / 80 MB RSS** | Single SQLite store per workspace, zero external services |

Reproduce locally:

```sh
python benchmarks/benchmark.py --terms 2000 --observations 2000 --queries 50
python benchmarks/mesh_benchmark.py --terms 2000 --page 100 --keep 1000
python benchmarks/worker_benchmark.py --terms 2000 --observations 2000 --batch 64
```

---

## Quickstart

Requires **Python 3.10+** (SQLite is bundled). All web assets and fonts ship inside the package—no Node build step required.

```sh
git clone https://github.com/oldpengwin/ATWINtology.git
cd ATWINtology
python -m pip install -e .
# optional extras: the semantic graph and/or the MCP server
python -m pip install -e ".[semantics,mcp]"
atwintology demo --owner demo && atwintology serve --open
```

Or with the uv project manager:
```sh
uv sync --extra semantics --extra mcp
uv run atwintology demo --owner demo && uv run atwintology serve --open
```

`serve` starts the local HTTP API, bundled browser UI, and background inbox worker on `http://127.0.0.1:8755`. Remove the synthetic demo ledger anytime with `atwintology demo --owner demo --reset`.

<details>
<summary>Create your own ledger from scratch</summary>

```sh
atwintology init --owner alex
atwintology ingest --owner alex \
  --text "Review the trace, then ship." \
  --author human \
  --definition "trace=the recorded path of a run"
atwintology look trace --owner alex
atwintology search "the path of a run" --owner alex
atwintology define trace "the recorded path of a run, with its timestamps" \
  --owner alex --mode update
atwintology serve --open
```

</details>

---

## Agent integration

An API, a skill file and an MCP attachment are **opt-in**—an agent can ignore all three. ATWINtology pairs a portable contract with a first-party host adapter:

1. **First-party host adapter (Cordis):** [`integrations/dsh-atwintology`](integrations/dsh-atwintology/README.md) hooks into the turn lifecycle—injecting the bounded delta before each model call, queueing both human and agent turns after completion, and registering 5 tools (`atwintology_look`, `atwintology_search`, `atwintology_sync`, `atwintology_define`, `atwintology_act`). Fails open if the service is down; the server still enforces `409` on writes.
2. **Portable agent skill:** Install [skill/SKILL.md](skill/SKILL.md) into any workspace for Claude Code, Cursor, Codex, or custom harnesses:
   ```sh
   atwintology install-skill --target .
   atwintology token create --owner alex --model <model-id> --label "coding agent"
   ```
3. **Loopback HTTP API + durable async inbox:** Send `X-Atwin-Agent-Id`, sync via `GET /api/v1/language/updates`, acknowledge via `POST /api/v1/language/ack`, and enqueue high-rate turns with `"async": true` (`202` receipt with `Idempotency-Key` protection).
4. **MCP attachment (stdio):** `uv run --extra mcp atwintology-mcp --owner <owner>` serves lookup, search, suggest, stats, the `atwin_validate` grammar check, `atwin_resume`, `atwin_updates`, `atwin_taxonomy`, and the optional semantic tools. Add `--write --scope agent --model <model>` to expose the agent-lane write tools; they enforce the same 409 sync gate as HTTP. No ATWINtology HTTP server is required. Client configs for Claude Code and Cursor are in [integrations/claude-code](integrations/claude-code/README.md) and [integrations/cursor](integrations/cursor/README.md). See [docs/MCP.md](docs/MCP.md).

See [docs/AGENT_INTEGRATION.md](docs/AGENT_INTEGRATION.md), [docs/LANGUAGE_MESH.md](docs/LANGUAGE_MESH.md), and [docs/MCP.md](docs/MCP.md) for the full wire protocol and MCP trust boundaries.

---

## Local models & embeddings

ATWINtology runs offline by default (`ATWINTOLOGY_EMBED_PROVIDER=auto` uses local Ollama if reachable, falling back to a deterministic `hash-256` baseline). To pin a local semantic model:

```sh
export ATWINTOLOGY_EMBED_PROVIDER=ollama
export ATWINTOLOGY_EMBED_MODEL=nomic-embed-text
export ATWINTOLOGY_LLM_PROVIDER=ollama
export ATWINTOLOGY_CHAT_MODEL=llama3.2

# Changing embedding space later (takes an automatic backup first)
atwintology reindex --provider ollama --model nomic-embed-text
```

OpenAI-compatible local endpoints (`ATWINTOLOGY_EMBED_PROVIDER=openai`, `ATWINTOLOGY_LLM_PROVIDER=openai`) are also supported. See [docs/LIMITS.md](docs/LIMITS.md) for what the hash fallback does and does not measure.

---

## CLI reference

| Command | Purpose |
| --- | --- |
| `init` / `demo` | Initialize a store and owner, or seed/reset the synthetic demo ledger |
| `ingest` / `define` | Record observations or create/update versioned definitions |
| `look` / `search` / `terms` | Inspect a word's revisions & 30-day timeline, hybrid search, or browse |
| `overview` / `grid` / `translate` | Ledger summary, PCA semantic plate, or concept-first translation |
| `ontology` | Describe, validate (SHACL + OWL-RL), export RDF, print the R2RML, or run a bounded SPARQL query (requires the `semantics` extra) |
| `approve` / `withdraw` / `approvals` | Pin an exact sense revision as the approved baseline, withdraw that approval, or list the approval log (the default current mode does not require it) |
| `taxonomy` | Add, delete, assign and list the owner's class hierarchy and sense classes |
| `handoff` / `resume` | Store a complete continuation checkpoint, or read the latest handoff and current meanings; `--context` prints a hook-ready block |
| `clarify` | List or resolve near-duplicate meaning prompts (`same` / `different`) |
| `token` | Create, list, or revoke scoped per-model credentials (SHA-256 hashed) |
| `serve` / `worker` | Run the local API + UI + inbox worker, or drain the inbox separately |
| `doctor` / `backup` / `reindex` | Check health, snapshot SQLite, or rebuild vectors in a new embedding space |
| `skill` / `install-skill` | Print or write `SKILL.md` for agent harnesses |
| `atwintology-mcp` | Stdio MCP attachment; read-only by default, `--write --scope agent` for agent-lane writes (optional `mcp` extra; see [docs/MCP.md](docs/MCP.md)) |

Run `atwintology <command> --help` for flags (`--json` is supported across data commands).

---

## Privacy, security & boundaries

- **Local by default:** Data stays in `.atwintology/` on your machine. Nothing leaves localhost unless you configure a remote model endpoint.
- **Scoped credentials:** With `ATWINTOLOGY_TOKEN` set, tokens are stored as SHA-256 hashes (shown once). Agent tokens can only write `agent:<owner>:<model>` and cannot write `human:<owner>` or resolve clarifications.
- **MCP write mode is explicit:** The stdio MCP attachment is bound to one owner and lane and re-authenticates every call. Without `--write` it is read-only. `--write --scope agent --model <model>` exposes agent-lane tools that require `atwin_sync`; they do not fall back to the HTTP master token. A human credential cannot write an agent lane, and an agent credential cannot approve. See [docs/MCP.md](docs/MCP.md).
- **Human-only approval:** Agent credentials cannot approve or withdraw. Every approval names one sense revision, the steward and the validation digest; the approval log is append-only. Owner scoping applies to describe, validate, export, SPARQL and approval history.
- **Bounded semantic reads:** The graph is materialized from one owner's rows on demand, and SPARQL runs in a read-only child process with a 30-second timeout and row, character, line and pattern caps. It makes no network requests.
- **Language record, not an execution sandbox:** ATWINtology tracks who defined what, when, and blocks stale semantic writes. It does not replace tool permissions or execution sandboxes. See [docs/SECURITY.md](docs/SECURITY.md).

---

## Tests & project layout

```sh
python -m pytest -q
uv run --extra mcp --extra semantics --extra dev pytest -q
python tests/ui/run_smoke.py
python tests/ui/run_site_smoke.py
uv run --extra mcp --extra semantics --extra dev ruff check src tests
uv run --extra mcp --extra semantics --extra dev mypy src/atwintology
uv run --extra mcp --extra semantics --extra dev bandit -c pyproject.toml -r src/atwintology -q
uv run --extra mcp --extra semantics --extra dev pytest tests/test_fuzz.py -q
```

The test suite covers tokenization, Unicode, timestamp timelines, revision lineage, lanes, scoped auth, CSRF/origin checks, hostile inputs, concurrent writers, async inbox receipts/idempotency/crash replay, worker lease expiry/fencing, secret handling, backup/restore, MCP stdio and write-mode lane parity, handoff/resume and taxonomy, Hypothesis properties, the optional semantic layer (T-Box inference, R2RML freshness, SHACL/OWL reports, SPARQL bounds and timeout, dangling mappings), approval lifecycle, owner/credential boundaries, and a Playwright + axe-core browser smoke suite across `360px`, `390px`, `720px`, and `1440px` viewports. CI also runs the CVE audit from the hash-pinned lock and a tag-driven signed release workflow (see [docs/RELEASE.md](docs/RELEASE.md)).

```text
src/atwintology/   Engine, HTTP API, CLI, bundled web UI, agent skill, MCP adapter and the ontology assets
integrations/      Cordis host adapter plus Claude Code, Cursor and generic MCP configs
site/              Public GitHub Pages site (zero-build static HTML/CSS/JS)
skill/             Vendor-neutral agent instruction (SKILL.md)
docs/              Architecture, API, data model, ontology, language mesh, MCP, security, limits
benchmarks/        Reproducible local storage, worker, and mesh benchmarks
tests/             Unit, integration, hostile-input, concurrency, and UI smoke tests
```

## License

MIT — see [LICENSE](LICENSE). Bundled fonts carry their OFL licenses under `src/atwintology/web/fonts/` and `site/assets/fonts/`.
