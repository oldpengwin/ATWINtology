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
  <a href="#agent-setup">Agent Setup</a>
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

# You know what `safe` means here. Your agent should too.

ATWINtology is a local dictionary for the words you and your coding agents use every day: `safe`, `ship`, `clean`, `trace`, `done`.

It records what each word means now, who changed it, and when.

It puts that meaning in front of the model before it writes.

When an agent is behind the shared feed, the server refuses the write.

**Type in shorthand. Get your exact standard on the first try.**

- **It runs on your laptop.** Python service, CLI, browser UI and one SQLite file per workspace. No account, no cloud, no telemetry.

- **It reaches the model before the turn.** The agent gets the current definitions in a short block before it writes.

- **It stops stale writes.** An agent that has fallen behind the shared feed gets `409 language_sync_required`. It syncs, then retries.

- **It gives the next agent the same state.** The leaving agent saves a checkpoint. The next one resumes from it.

- **It keeps the final say with you.** Agents cannot overwrite human definitions, and only a human can approve one.

- **It fits the tools you already use.** CLI, local UI, HTTP API and MCP (Model Context Protocol). Claude, Cursor, Codex, OpenCode and other MCP clients can connect. The DeepSeek Harness Cordis adapter runs on the same local server; no website is required.

- **It sets up your agent in one command.** `atwintology install --model <model>` installs the skill and the always-loaded language rule, creates or reuses the token, and patches Claude Code, Cursor, Codex and OpenCode. It wires the agent's own lane for read, define and act by default; add `--read-only` to keep it read-only.

- **The graph is optional.** The core runs without RDF, OWL or SPARQL. Install the `semantics` extra when you want the graph.

The words are yours. So is the record.

Start with the [quickstart](#quickstart). The [live site](https://oldpengwin.github.io/ATWINtology/) shows the grid and has a guide you can ask about the repository. Read the [API](docs/API.md). Free and open source (MIT).

---

## Same migration. Twice.

Ask for "Make the migration safe."

| | Without ATWINtology | With ATWINtology |
| --- | --- | --- |
| **What `safe` means** | Three private readings: covered by tests, reversible, no data loss. | One shared revision: reversible, zero data loss, covered by tests. |
| **What happens** | One agent drops a legacy column. Another skips rollback and tests. | An agent that has not synced gets `409`. The agent syncs, challenges, and a human approves the shared revision. |
| **Result** | Stale writes land. The migration breaks. | No stale write. The human's rule holds. |

<p align="center">
  <a href="https://oldpengwin.github.io/ATWINtology/">
    <img src="docs/assets/overview.png" alt="The ATWINtology public site" width="100%">
  </a>
</p>

---

## Quickstart

You need Python 3.10+.

SQLite ships with Python. The browser UI and fonts ship in the package, so there is no Node build.

```sh
git clone https://github.com/oldpengwin/ATWINtology.git
cd ATWINtology
python -m pip install -e .
# optional extras: the semantic graph, the MCP server, or both
python -m pip install -e ".[semantics,mcp]"
atwintology demo --owner demo && atwintology serve --open
```

Or use uv:

```sh
uv sync --extra semantics --extra mcp
uv run atwintology demo --owner demo && uv run atwintology serve --open
```

`serve` starts the local HTTP API, the browser UI and the background worker at `http://127.0.0.1:8755`.

The demo data is synthetic. Delete it with `atwintology demo --owner demo --reset`.

<details>
<summary>Create your own ledger</summary>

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

## Agent setup

After installing the package, one command wires the skill, token, language rule and MCP configs:

```sh
atwintology install --owner alice --model claude-sonnet
```

It:

- detects Claude Code, Cursor, Codex and OpenCode on this machine;

- writes `./atwintology/SKILL.md` and installs the always-loaded language rule in `CLAUDE.md`, `AGENTS.md` and `.cursor/rules/atwintology.mdc` as each client needs;

- creates or reuses one scoped agent token;

- patches each detected client's user-level MCP config;

- wires the agent's own lane for read, define and act by default; `--read-only` keeps the attachment read-only.

The agent path uses the stdio MCP server. No ATWINtology website or HTTP service needs to be running.

The token goes into those private configs and is not printed. User-level configs keep it out of the repository.

Restart the detected clients after the command finishes.

Use `--client claude,cursor` to choose clients. Use `--dry-run` to preview, and `--rotate-token` to replace the saved token. `atwintology setup` is an alias.

The manual per-client setups below remain available.

---

## How it works

### Terms

- **Owner:** one ledger.

- **Lane:** one writer's place in that record, either the person or one agent model. The human lane is `human:<owner>`; an agent lane is `agent:<owner>:<model>`.

- **Cursor:** the feed position an agent last read.

- **Sense:** one meaning of a word; the same spelling can carry more than one.

### 1. Put the current meaning in front of the agent

The host adapter reads the feed for the owner and adds the effective definitions before the model call.

Current mode is the default: the latest revision takes effect at once. Steward mode keeps the approved revision and marks a new meaning as a proposal.

```text
# injected before the turn (cursor 414)
safe: reversible, zero data loss, covered by tests (current · #414)
ship: CI green, changelog updated, tagged release (current · #398)
```

### 2. Stop stale writes at the boundary

A write carries the cursor the agent has seen.

If the feed has moved, the server refuses the write and returns:

```json
HTTP/1.1 409 Conflict
{
  "error": "language_sync_required",
  "agent_cursor": 0,
  "latest_seq": 412,
  "sync": "/api/v1/language/updates"
}
```

The agent reads the new events, acknowledges the new cursor, and retries.

It can also send one of five acts: `propose`, `challenge`, `confirm`, `defer` or `clarify`.

### 3. Keep the record and let people settle conflicts

Every use has a timestamp. Every revision keeps the lane that wrote it.

When two terms are close, the queue asks a person "same or different?" It does not merge them.

Search combines SQLite full-text with local embeddings.

The grid places words by meaning and moves them when the meaning changes.

---

## Agent integration

The one-command setup above is the fast path. The manual pieces below remain available for per-client configs, hooks and a host adapter.

The CLI and UI work without an agent. The HTTP API, the skill and the MCP server are optional.

### MCP (Model Context Protocol)

`atwintology-mcp` is a local MCP server over the same store. It reads and writes on standard input and output.

It starts read-only when launched by hand. Add `--write --scope agent --model <model>` to expose the agent-lane tools. The one-command setup attaches the agent's own lane in write mode by default; `--read-only` keeps it read-only. It does not need the HTTP server.

- Start a turn with `atwin_resume`. It returns the latest handoff, new feed events, current meanings, the taxonomy and open clarifications.

- `atwin_sync` reads and acknowledges the cursor. A write without a current cursor returns `language_sync_required`.

- `atwin_define`, `atwin_ingest`, `atwin_act`, `atwin_classify`, `atwin_unclassify`, `atwin_resolve` and `atwin_handoff` follow the same lane and sync rules as HTTP.

- A leaving agent calls `atwin_handoff` with its checkpoint. The store keeps it whole or refuses it above 65,536 bytes. The next agent calls `atwin_resume`.

- `atwin_clarifications` reads the queue. In current mode an agent may resolve a near-duplicate pair as `same` or `dismiss`. `different` and steward mode stay with a person. Stale current-mode questions expire with a feed event.

- Repeated revisions or challenges on one word return `term_contention` and a cooldown. A lead lane or a human write breaks it.

```sh
python -m pip install -e ".[mcp,semantics]"
atwintology token create --owner alice --kind agent --model claude-sonnet --label "Claude Code"
atwintology-mcp --owner alice --scope agent --model claude-sonnet --write --client-id claude-code
```

The client uses its own agent credential in `ATWINTOLOGY_MCP_TOKEN`. A human credential cannot write an agent lane, and an agent credential cannot approve a definition.

`atwintology resume --owner alice --scope collated --context --detect-workspace` prints a block a `SessionStart` hook can pass to the model.

`atwintology-hook-delta` sends only new feed events between turns and does not acknowledge the MCP cursor. The `Stop` hook can queue a bounded code or transcript harvest.

Client configs and hook examples live in [integrations/claude-code](integrations/claude-code/README.md), [integrations/cursor](integrations/cursor/README.md), [integrations/codex](integrations/codex/README.md), [integrations/opencode](integrations/opencode/README.md) and [integrations/generic-mcp](integrations/generic-mcp/README.md).

### Host adapter and skill

The Cordis adapter, [`integrations/dsh-atwintology`](integrations/dsh-atwintology/README.md), runs around each turn.

It adds the current definitions before each model call, queues human and agent turns after each one, and registers five tools: `atwintology_look`, `atwintology_search`, `atwintology_sync`, `atwintology_define` and `atwintology_act`.

The adapter uses the same local stdio MCP server for the agent path and the CLI for the human lane, so it does not need the web view or the HTTP service. It remains fail-open; the server still enforces `409` when a write needs a sync.

For manual setup, install the portable skill and create a credential:

```sh
atwintology install-skill --target .
atwintology token create --owner alex --model <model-id> --label "coding agent"
```

The HTTP API accepts `X-Atwin-Agent-Id`. Agents sync with `GET /api/v1/language/updates`, acknowledge with `POST /api/v1/language/ack`, and can queue high-rate turns with `"async": true`.

ATWINtology protects the `202` receipt with an `Idempotency-Key`.

Full details are in [docs/AGENT_INTEGRATION.md](docs/AGENT_INTEGRATION.md), [docs/LANGUAGE_MESH.md](docs/LANGUAGE_MESH.md) and [docs/MCP.md](docs/MCP.md).

---

## Branch workspaces

A branch can keep its own store. `ATWINTOLOGY_WORKSPACE` or `atwintology-mcp --detect-workspace` selects it.

It starts as a copy of main, so a feature branch cannot leak into main while agents work.

Merge the branch's definition revisions when you are ready:

```sh
atwintology workspace merge --from feat/oauth --owner alice --strategy skip
```

`skip` is the default and leaves a sense that is new since the copy; `overwrite` is explicit.

The merge applies new revisions to main and reports skipped conflicts.

Observations, approvals and taxonomy assignments stay in their own store.

`ATWINTOLOGY_DB` is one explicit store and cannot be combined with a non-main workspace.

---

## Taxonomy

A word can sit near another word on the grid and still take a different path through the class tree.

The taxonomy groups words into classes for each owner: classes can have parents, and a sense can belong to more than one class.

The Map view draws shared-class ropes and the class hierarchy.

```sh
atwintology taxonomy add Animal --owner alice
atwintology taxonomy add Mammal --owner alice --parent Animal
atwintology taxonomy add Fish --owner alice --parent Animal
atwintology taxonomy assign --owner alice --term dolphin --class Mammal
atwintology taxonomy assign --owner alice --term fish --class Fish
```

Dolphin and fish can sit close on the grid; the ropes show connected classes, not proximity.

The taxonomy works without the semantic extra and also appears in the optional graph as `atw:TaxonomyClass` and `atw:inClass`.

---

## Optional semantic graph

The core product does not need RDF, OWL, SHACL, a graph database or a separate server.

Install the `semantics` extra when you want the graph.

- **Facts and rules.** The package writes RDF facts, RDFS kinds, OWL rules and SHACL checks. R2RML maps the classes back to SQLite tables.

- **One SQLite file.** ATWINtology builds the graph from that file when you ask. The graph store is not a second copy.

- **Checks run both ways.** OWL-RL adds what follows, including `owl:sameAs` from functional properties. SHACL reports what the data does not satisfy. The report names `owl:sameAs`; the product never uses it to merge terms.

- **Reads are bounded.** Describe, validate, export, read the R2RML and run a bounded `SELECT` or `ASK` query in a separate process. The graph tools refuse SPARQL Update, `SERVICE`, `FROM`, `REGEX`, `REPLACE` and unbounded paths.

- **Approval is optional.** Current mode makes the latest revision effective at once. Steward mode keeps the approved revision and marks an unapproved meaning as a proposal. An agent credential cannot approve. The approval log is append-only.

```sh
atwintology ontology validate --owner alex --json
atwintology ontology export --owner alex --format turtle --output atw.ttl
atwintology ontology query --owner alex \
  --query "SELECT ?sense ?definition WHERE { ?sense a atw:Sense ; skos:definition ?definition }"
```

The checks live in [`atwintology.ttl`](src/atwintology/ontology/atwintology.ttl) and [`shapes.ttl`](src/atwintology/ontology/shapes.ttl). The Semantics view in the app runs the same check, reads the classes and mapping, and accepts the bounded query.

Without the extra, it shows the install command and the rest of the app keeps working. The full model, the rules and the deliberate deviations are in [docs/ONTOLOGY.md](docs/ONTOLOGY.md).

---

## Measured performance

Measured on a Ryzen 9 3950X, Windows 11, Python 3.13.5, `hash-256` embedder and one SQLite WAL file with 2,000 terms and 8,000 uses.

The full method and ceilings are in [benchmarks/README.md](benchmarks/README.md) and [docs/PERFORMANCE.md](docs/PERFORMANCE.md).

| Operation | Measured | Notes |
| --- | --- | --- |
| Strict `409` sync gate check | **23 µs** | Keyset lookup on `(owner_id, seq)` |
| Async write-behind enqueue | **0.14–0.23 ms** | Producer wait vs. ~2.6 ms direct ingest |
| Language feed page (100 events) | **~1 ms** | Keyset-paginated with payload parsing |
| Warm hybrid search (FTS5 + RRF) | **16–20 ms** | Incremental vector index over 2,000 terms |
| Semantic grid projection (PCA) | **0.19–0.24 s** | Computed on demand, off the write path |
| Storage and memory | **17 MB / 80 MB RSS** | One SQLite store per workspace, no external services |

Reproduce locally:

```sh
python benchmarks/benchmark.py --terms 2000 --observations 2000 --queries 50
python benchmarks/mesh_benchmark.py --terms 2000 --page 100 --keep 1000
python benchmarks/worker_benchmark.py --terms 2000 --observations 2000 --batch 64
```

---

## Local models and embeddings

ATWINtology runs offline by default. `ATWINTOLOGY_EMBED_PROVIDER=auto` uses local Ollama if it is reachable; otherwise it uses a deterministic `hash-256` baseline.

Pin a local model with:

```sh
export ATWINTOLOGY_EMBED_PROVIDER=ollama
export ATWINTOLOGY_EMBED_MODEL=nomic-embed-text
export ATWINTOLOGY_LLM_PROVIDER=ollama
export ATWINTOLOGY_CHAT_MODEL=llama3.2

# Changing the embedding space later takes an automatic backup first.
atwintology reindex --provider ollama --model nomic-embed-text
```

OpenAI-compatible local endpoints work with `ATWINTOLOGY_EMBED_PROVIDER=openai` and `ATWINTOLOGY_LLM_PROVIDER=openai`.

See [docs/LIMITS.md](docs/LIMITS.md) for what the hash fallback measures.

---

## CLI reference

| Command | What it does |
| --- | --- |
| `install` / `setup` | Install the skill, create a token and patch detected MCP clients |
| `init` / `demo` | Create a store and owner, or seed/reset the synthetic demo |
| `ingest` / `define` | Record observations or create and update definitions |
| `look` / `search` / `terms` | Read a word, search, or browse the lexicon |
| `overview` / `grid` / `translate` | Summary, semantic grid, or concept-first translation |
| `ontology` | Describe, validate, export, print the mapping or query the graph (needs `semantics`) |
| `approve` / `withdraw` / `approvals` | Set a baseline, remove it, or read the approval log |
| `taxonomy` | Add, delete, assign and list classes |
| `handoff` / `resume` | Save a checkpoint or read the latest handoff and current meanings |
| `clarify` | List or resolve near-duplicate prompts |
| `token` | Create, list or revoke scoped credentials |
| `serve` / `worker` | Run the API, UI and worker, or drain the inbox |
| `doctor` / `backup` / `reindex` | Check health, back up SQLite or rebuild vectors |
| `skill` / `install-skill` | Print or write `SKILL.md` |
| `atwintology-mcp` | Local MCP server over standard input and output; read-only by default |

Run `atwintology <command> --help` for flags. `--json` works across the data commands.

---

## Privacy and limits

- **Local by default.** Data stays in `.atwintology/` on your machine. Nothing leaves localhost unless you configure a remote model endpoint.

- **Scoped credentials.** With `ATWINTOLOGY_TOKEN` set, the service stores tokens as SHA-256 hashes and shows each one once. An agent token can write only its own agent lane. It cannot write the human lane or resolve a `different` clarification.

- **MCP write mode is explicit.** The MCP process binds to one owner and lane and checks its credential on each call. Without `--write` it is read-only. With `--write --scope agent --model <model>` it exposes agent-lane tools that require `atwin_sync`. It does not fall back to the HTTP master token.

- **Only a human can approve.** An agent credential cannot approve or withdraw. Each approval names one revision, the steward and the validation digest. The approval log is append-only.

- **Bounded graph reads.** The graph builds from one owner's rows. SPARQL runs in a read-only child process with a 30-second timeout and caps on rows, characters, lines and patterns. It makes no network requests.

- **A record, not an execution sandbox.** ATWINtology records who defined what and when, and it blocks stale writes. It does not replace tool permissions or execution sandboxes. See [docs/SECURITY.md](docs/SECURITY.md).

---

## Tests and project layout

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

The suite covers the engine and the browser UI.

It checks tokenization, Unicode, timelines, lanes, scoped auth, origin checks, hostile input, concurrent writers, inbox receipts and replay, worker leases, secrets, backup and restore, MCP and lane parity, handoff, taxonomy, the optional graph and approval boundaries.

A Playwright and axe smoke runs at `360px`, `390px`, `720px` and `1440px`.

CI also runs the CVE audit and the signed release workflow in [docs/RELEASE.md](docs/RELEASE.md).

```text
src/atwintology/   Engine, HTTP API, CLI, web UI, agent skill, MCP adapter and ontology assets
integrations/      Cordis host adapter plus Claude Code, Cursor, Codex, OpenCode and generic MCP configs
site/              Public GitHub Pages site (static HTML/CSS/JS)
skill/             Vendor-neutral agent instruction (SKILL.md)
docs/              Architecture, API, data model, ontology, language mesh, MCP, security, limits
benchmarks/        Reproducible storage, worker and mesh benchmarks
tests/             Unit, integration, hostile-input, concurrency and UI smoke tests
```

## License

MIT — see [LICENSE](LICENSE). Bundled fonts carry their OFL licenses under `src/atwintology/web/fonts/` and `site/assets/fonts/`.
