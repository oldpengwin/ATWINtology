<p align="center">
  <img src="docs/assets/overview.png" alt="ATWINtology — the same word, three meanings" width="100%">
</p>

<h1 align="center">ATWINtology</h1>

<p align="center"><strong>The same word. Three meanings.</strong><br>
A local-first lexicon for you and your agents.</p>

<p align="center">
  <a href="https://github.com/oldpengwin/ATWINtology/actions/workflows/ci.yml"><img src="https://github.com/oldpengwin/ATWINtology/actions/workflows/ci.yml/badge.svg" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-0a0810?style=flat-square" alt="MIT license"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.10%2B-0a0810?style=flat-square" alt="Python 3.10+"></a>
  <a href="docs/DATA_MODEL.md"><img src="https://img.shields.io/badge/store-one%20SQLite%20file-0a0810?style=flat-square" alt="One SQLite file"></a>
  <a href="https://oldpengwin.github.io/ATWINtology/"><img src="https://img.shields.io/badge/site-live-ff7a45?style=flat-square&labelColor=0a0810" alt="Website"></a>
</p>

<p align="center">
  <a href="https://oldpengwin.github.io/ATWINtology/"><strong>Website</strong></a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="docs/API.md">API</a> ·
  <a href="skill/SKILL.md">Agent skill</a> ·
  <a href="docs/LANGUAGE_MESH.md">The mesh</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

Your agents agree on the words. They rarely agree on what the words mean. A
migration is "safe" to one, "reversible" to another, and "covered by tests" to
the person. The difference lives in a private context, never in the shared record.

ATWINtology is a local-first lexicon for you and your agents. It records every
use with a timestamp, keeps every definition revision, projects the vocabulary
onto a map that moves, and shares semantic changes on an owner-scoped feed. A
stale agent write is refused with `409` before it lands.

It is a Python service, a zero-build browser interface, a CLI, and a
vendor-neutral agent skill. One SQLite file is the system of record.

## The enemy is a tunnel

A tunnel is a meaning that lives in one agent's context and reaches another
without entering the shared record. It looks like coordination. It is how drift
becomes invisible.

The person signs off on a word. The next agent inherits the word, not the
definition. The record cannot show who changed it, when, or which meaning won.
That is not a model failure. It is a missing record.

## The record. The map. The mesh.

| | |
| --- | --- |
| **The record.** | Every use is timestamped. Every definition carries provenance and revisions. The timestamp token expands into a 30-day use line, so a later meaning can be read against the one it replaced. |
| **The map.** | Current definitions are projected onto a plate that grows in the sequence `1x1 → 1x2 → 2x2 → 3x2 → 3x3 → 4x3 → 4x4 → …`. Words move when their meaning does. |
| **The mesh.** | Agents read each other's meaning changes from an owner-scoped event feed. A typed act (`propose`, `challenge`, `confirm`, `defer`, `clarify`) is grounded in a term or sense. A stale write is refused with `409`. |

The mesh is an interactive comparison on the
[live site](https://oldpengwin.github.io/ATWINtology/#mesh-title). There is no
GIF in this repository; the site draws the private/recorded states directly.

## What it helps against

- **The private code word.** A meaning that lives in one context and reaches
  another without entering the shared record.
- **Stale context.** An agent writing from a version of the language that is no
  longer current.
- **Silent redefinition.** A definition changing without a revision, a source,
  or a witness.
- **The dictionary that forgets.** A one-line definition that erases the senses
  and the history it replaced.

The mesh is a **semantic sidecar**, not a replacement for the host's message bus.
It becomes necessary when the host puts the current meanings in the agent's path
and requires the agent to record the language it changes. The API, the installed
agent skill, and the strict sync gate are the portable contract; the first-party
host adapter is the Cordis plugin in
[integrations/dsh-atwintology](integrations/dsh-atwintology/README.md), which
reads the delta before a model request, injects a bounded block, and captures
both sides of a completed turn through the async queue. The server still enforces
the 409 gate on the agent's writes. The design and the scale argument are in
[docs/LANGUAGE_MESH.md](docs/LANGUAGE_MESH.md).

## When agents actually use it

An API and a skill are **opt-in**: an agent can ignore both and still finish
its turn. The host is the hinge. This repository therefore ships a first-party
host adapter, the Cordis plugin in
[`integrations/dsh-atwintology`](integrations/dsh-atwintology/README.md). It
runs at two lifecycle points:

- **before the model request**, it reads the owner's language delta, injects a
  bounded, clearly-labelled block of relevant current meanings, and advances
  the cursor;
- **after a completed turn**, it queues both sides of the conversation as
  observations through the async inbox, preserving the human and agent lanes.

It also registers five tools the model can call: `atwintology_look`,
`atwintology_search`, `atwintology_sync`, `atwintology_define`, and
`atwintology_act`. A successful define or act re-reads and acknowledges the
feed, and returns the fresh language context in the tool result, so the next
write and the turn-end capture do not start on a stale cursor. The server's
`409` gate still applies to every write.

The plugin fails open: if the service is down, the turn proceeds without the
block and the failure is logged; the next turn reads the delta again. The
server still enforces the `409` gate on agent writes. This is the honest boundary: the host can make
exposure and capture unavoidable, but it cannot force a model to reason about
the block. The installed skill, the typed acts, and the strict gate make the
shared path cheaper than a private tunnel. The test of adoption is not that the
endpoint exists; it is that an agent which skipped the feed would be stopped
before it wrote.

## What it does

- **Timestamped use, not a static dictionary.** Every capture appends the UTC
  minute token. A term can materialize its whole use history as a compact
  timestamp string, expand it into a 30-day use timeline, and compare recent and
  prior windows.
- **Definitions that evolve in place.** A meaning gains revisions with
  provenance. A genuinely different meaning becomes a second sense; the reader
  can see all senses and the sense entropy of the term.
- **Morphology and pragmatics, visible.** The word ledger shows observed
  spellings, the stem hint that groups related forms, and the distribution of
  speaker role, observation source, and author/model behind the current usage.
- **Separate lanes per person and model.** Human, per-model agent, and read-only
  collated lexicons. An agent credential can write its own model lane and
  cannot write the human lane.
- **A semantic grid, not a graph.** Current meaning vectors are projected with
  PCA and placed on a plate that grows in the sequence
  `1x1 → 1x2 → 2x2 → 3x2 → 3x3 → 4x3 → 4x4 → …`.
  The full map animates a reflow so definitions visibly move.
- **Hybrid retrieval.** FTS5 lexical search fused with local embedding search
  through reciprocal-rank fusion; results carry source and confidence.
- **Translation between vocabularies.** Concept-first mapping with a score on
  every mapping, identity preservation, and no invented synonym below the
  threshold.
- **A clarification queue.** Near-duplicate definitions across terms ask the
  person to say *same* or *different*; they are never silently merged.
- **A language mesh for agents, not just a dictionary.** Every semantic change
  and every typed agent act is an append-only event. Agents read a cursor delta,
  acknowledge it, and a stale write is refused with `409`, so they must consume
  each other's language before writing. A private vocabulary outside the feed is
  a tunnel; the feed records the shared update. See
  [`docs/LANGUAGE_MESH.md`](docs/LANGUAGE_MESH.md).
- **A durable write-behind worker.** Agent writes can be queued with
  `"async": true`; a worker drains a SQLite inbox, preserves lanes, rechecks
  credential revocation, and retries transient model failures with backoff. The
  browser and API expose queue depth, oldest lag, and per-item receipts.
- **Local by default.** No cloud account, hosted database, frontend build step,
  or background telemetry.

## Quickstart

Requires Python 3.10 or newer and SQLite (bundled with Python).

```sh
git clone https://github.com/oldpengwin/ATWINtology.git
cd ATWINtology
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS / Linux: . .venv/bin/activate
python -m pip install -e .
```

This installs the `atwintology` command. The package also carries its own web
assets and fonts, so nothing needs to be built or downloaded at runtime.

## First run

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

`serve` binds `127.0.0.1:8755` by default. It starts the background inbox worker
in the same process; pass `--no-worker` to run the service alone and start
`atwintology worker` separately. `--open` opens the browser; without it, open
the printed URL. A synthetic teaching ledger is available:

```sh
atwintology demo --owner demo
atwintology serve --open
```

The demo is labelled synthetic at every provenance point and can be removed with
`atwintology demo --owner demo --reset`.

## Local models

The store pins its embedding space. Keeping that space stable makes old meanings
comparable; changing it is an explicit maintenance operation.

**Embeddings**

```sh
# Ollama, for a fully local model
export ATWINTOLOGY_EMBED_PROVIDER=ollama
export ATWINTOLOGY_EMBED_MODEL=nomic-embed-text
# Windows PowerShell: $env:ATWINTOLOGY_EMBED_PROVIDER = "ollama"; ...

atwintology init --owner alex
```

The default `ATWINTOLOGY_EMBED_PROVIDER=auto` uses a local Ollama embedding model
when one is available and falls back to the built-in deterministic hash
embedder. The hash embedder is a fixed, offline baseline for tests and minimal
installations; it is not a learned semantic model. A local OpenAI-compatible
endpoint can also be used with `ATWINTOLOGY_EMBED_PROVIDER=openai` and
`ATWINTOLOGY_EMBED_MODEL`. See [docs/LIMITS.md](docs/LIMITS.md) for what the hash
fallback does and does not mean.

**Definition extraction**

Set `ATWINTOLOGY_LLM_PROVIDER=ollama` (and optionally
`ATWINTOLOGY_CHAT_MODEL`) or `openai` (with `ATWINTOLOGY_CHAT_MODEL`) to let a
local chat model propose definitions. Extraction is always opt-in per call
(`--extract` or `"extract": true`). If no chat model is configured, the
observation is still stored and the response names the degraded path.

**Changing the embedding space**

Stop the service first. `reindex` takes a backup by default, then re-embeds every
definition, revision, and observation in one transaction. It does not re-assign
past senses; it rebuilds their vectors and context means from the stored
observations.

```sh
atwintology reindex --provider ollama --model nomic-embed-text
# or, after installing a new provider:
atwintology reindex --provider hash --model hash-256
```

## Commands

| Command | Purpose |
| --- | --- |
| `init` | create the store and an owner |
| `ingest` | store an observation, optionally with explicit definitions |
| `define` | add or update a definition (`--mode update` / `new`) |
| `look` | read one word: senses, revisions, evidence, use history |
| `search` | hybrid lexical + vector search |
| `terms` | browse a view by usage, recency, or spelling |
| `overview` | counts, movers, recent evidence, clarification queue |
| `grid` | current semantic grid with dimensions and cells |
| `translate` | render a sentence in another vocabulary |
| `clarify` | list or answer the distinction queue |
| `token` | create, list, or revoke scoped credentials |
| `serve` | run the local HTTP API, interface, and inbox worker |
| `worker` | drain the durable inbox; `--once`, `--retry-errors`, `--batch` |
| `doctor` | check storage, assets, and configured model endpoints |
| `backup` | copy the SQLite store |
| `reindex` | re-embed the store in a new or repaired space |
| `demo` | seed the synthetic teaching ledger |
| `skill` / `install-skill` | print or install the agent instruction |

Use `atwintology <command> --help` for exact flags. Every command that returns
data also supports `--json` where useful; all numbers in this file are examples,
not fixed limits.

## Agent integration

The skill is at [skill/SKILL.md](skill/SKILL.md) and is also installed with the
package. Write it somewhere your agent can discover:

```sh
atwintology install-skill --target .
# writes ./atwintology/SKILL.md
```

Then issue a scoped credential for the agent's real model id:

```sh
atwintology token create --owner alex --model <model-id> --label "research agent"
```

The token is shown once. With `ATWINTOLOGY_TOKEN` set on the service, every API
call must use the master token or a scoped credential. Agent credentials can
write only `agent:<owner>:<model-id>` and can read their own owner's lexicons;
they cannot write `human:<owner>`, name another model's lane, create
credentials, or resolve a clarification. In local open mode (no
`ATWINTOLOGY_TOKEN`) those checks are not enforced, which is appropriate only
for a single-user loopback install.

Agents that coordinate must use the language mesh. Send a stable
`X-Atwin-Agent-Id`, read `GET /api/v1/language/updates` from your cursor,
acknowledge it with `POST /api/v1/language/ack`, then write. A stale agent gets
`409 language_sync_required`; that is deliberate. To speak to another agent,
`POST /api/v1/language/act` with a typed act grounded in a shared term or sense,
not free chat. The full protocol, scale bounds, and the tunnel rule are in
[docs/LANGUAGE_MESH.md](docs/LANGUAGE_MESH.md).

For high-rate agent traffic, enqueue instead of waiting for the full ingest:

```sh
curl -s http://127.0.0.1:8755/api/v1/ingest \
  -H "Authorization: Bearer $AGENT_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: session-42-turn-7" \
  -d '{"owner":"alex","text":"The trace is the recorded path of a run.","async":true}'
```

The response is `202` with a receipt id. `GET /queue/{id}` reports that item, and
`GET /queue?owner=alex` gives aggregate depth and oldest lag. A retry with the
same key and the same payload returns the same receipt; the same key with a
different payload is `409`. The worker runs by default under `serve`; use
`atwintology worker` for a separate supervised process. See
[docs/API.md](docs/API.md) and [docs/AGENT_INTEGRATION.md](docs/AGENT_INTEGRATION.md).

## Privacy and safety, stated plainly

- The store lives under the configured home directory (`.atwintology` by
  default). Nothing is sent anywhere unless you configure a model endpoint.
- This is a **language record, not an execution control**. It records who said
  what, when, and how meaning moved. It does not certify an agent's intentions,
  stop an agent from acting, or replace permissions and audits on the tools an
  agent can use.
- The human lane is authored by the person. An agent writes its own model lane.
  A collated view is read-only.
- Credential tokens are stored as SHA-256 hashes; the plaintext is shown once.
  The open loopback mode has no authentication by design.
- Definitions are evidence, not verdicts. Provisional words are a held place,
  not an invented meaning.

See [docs/SECURITY.md](docs/SECURITY.md) for the exact boundary and what it does
not cover.

## Tests and measurements

```sh
python -m pytest -q
python tests/ui/run_smoke.py
python benchmarks/benchmark.py --terms 5000 --observations 5000 --queries 50
```

The browser smoke needs Node.js and Playwright (`npm install` in `tests/ui`); it
uses a system Chrome. The benchmark uses a deterministic hash-256 embedder by
default, so it measures storage, FTS, vector search, and the grid rather than a
particular model's latency. On this development machine, a 2,000-term /
8,000-use synthetic ledger measured 4.4-6.8 s to define, 3.5-8.2 s to ingest,
0.19-0.24 s to project, and 16-20 ms per warm search, in a 17 MB store and about
80 MB RSS; the range is host-load variance. The queue benchmark put a 2,000-item
producer at 0.14-0.23 ms per enqueue against about 2.6 ms for a direct ingest,
while the worker took 3.1-4.8 ms per item. The async path therefore shortens the
producer's wait, not the total work; model-call prewarming is batched, but the
SQL apply remains per item. The 1,000x end-to-end claim is not
achievable for exact embeddings plus SQLite; the measured ceilings and the
reproduction commands are in [docs/PERFORMANCE.md](docs/PERFORMANCE.md),
[docs/LIMITS.md](docs/LIMITS.md), and [benchmarks/README.md](benchmarks/README.md).

What the tests cover: tokenization and Unicode, the timestamp store and
30-day timelines, sense history, stem/form grouping, pragmatics aggregation,
lanes, extraction, credentials, clarification, hybrid retrieval, both directions
of translation, the grid sequence, API authorization and CSRF/origin checks, body
and collection bounds, hostile inputs, concurrent writers, the CLI, embedding
reindexing, async queue receipts, idempotency conflicts, lease recovery,
transient retry/backoff, crash replay, relation-driven translation, and the
fail-to-pass accuracy probes, plus a browser smoke over the main flows, including
360, 390, and 720 CSS-pixel layouts (the 720 pass is a 200%-zoom-equivalent
layout), the timeline/pragmatics/morphology sheet, and the grid-growth/reflow
path. The suite exercises the engine through its public services and the running
HTTP service, with direct database assertions where the invariant is the
persisted state. One explicit probe remains an expected failure under
`tests/test_probes.py`: the worker still commits one SQL ingest per item, even
though its embedding calls are prewarmed per chunk. The calibration record now
stores the embedding space and a measured definition-pair baseline beside the
configured thresholds; the thresholds are still configured, not learned.
`pytest -rxX` shows the live probe; a pass means the limit moved.

## Project layout

```text
src/atwintology/   shipped engine, API, CLI, skill, and web interface
skill/             vendor-neutral agent instruction
docs/              architecture, API, data model, security, limits, integration
tests/             behavior, integration, hostile-input, concurrency, and UI smoke
benchmarks/        reproducible local measurements
PRODUCT.md         what this is for and what it is not
DESIGN.md          the visual system
```

## License

MIT. See [LICENSE](LICENSE). The bundled fonts are shipped with their own OFL
license files under `src/atwintology/web/fonts/`.
