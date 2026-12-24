# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

A local Python 3.10+ service with SQLite (WAL, FTS5), numeric vectors, an
optional open-standards semantic layer (RDF, RDFS, OWL-RL, SHACL, R2RML), a
stdio MCP server, and a zero-build HTML/CSS/JS interface. The command line, MCP,
and HTTP API use the same engine. No hosted account, browser extension, or
required model vendor.

## Users

People who work with one or more AI agents and want their agents to use their
own vocabulary correctly. A second user is the agent itself: it reads and writes
the lexicon through MCP, the CLI, or HTTP without depending on a particular
agent framework. Standard MCP clients (Claude Code, Cursor and others) can use
the shared store directly. A third user is a collaborator who receives a
translated utterance rendered in their own vocabulary.

## Product Purpose

ATWINtology keeps a private, changing dictionary of how an individual uses
words and how that usage changes over time. It records each use with a
timestamp and context, attaches definitions and local embeddings, builds a
semantic map and a shared taxonomy overlay, and translates meaning between two
vocabularies. When the semantic extra is installed, it also writes the meaning
down as open-standard RDF with SHACL checks and an R2RML mapping back to SQLite.
Current mode makes the latest revision effective by default so headless agents
can continue; a human can pin an exact revision as an optional baseline in
steward mode. Agent and model meanings remain visible with their provenance and
an agent credential cannot approve. The product succeeds when a fresh
installation can capture a real conversation, produce a browsable entry and map
position, hand a turn to a fresh agent without private state, add and use a
taxonomy class, translate a custom term for another person without an external
service, and let two concurrent agents run on separate branches without leaking
experimental meanings into main.

## Positioning

Most dictionaries store a word once. ATWINtology stores the observed life of a
word: its use history, definition revisions, provenance, confidence, and
movement through meaning. The meaning is written down: RDF facts, RDFS kinds,
OWL rules, SHACL checks, and mappings back to the tables where the data lives.
Vectors are a retrieval index over those written definitions, not a substitute
for them. The same mechanism serves human reading, agent tools, low-friction
cross-person translation, and a steward's approval of the exact revision that
is governed.

The design is an explicit T-Box, a mapped A-Box, closed-world checks, and a
human in control when a governed baseline is wanted.

## Operating Context

- A person works in a chat, coding session, or research session with one or more
  agents. Each turn can be sent to the lexicon with its timestamp and speaker.
- Agents run locally or remotely and write through the same small API or the
  stdio MCP server. Standard clients can use MCP without running the ATWINtology
  HTTP server; a shell command remains the smallest integration.
- Agents that work together read each other's language changes from a shared
  cursor feed, acknowledge them, and answer with typed acts grounded in a term or
  sense. A private vocabulary passed outside that feed is the tunnel this design
  removes; the shared record is the update.
- A standard client can install a mid-session delta hook so an agent sees new
  meanings before each turn and tool call without a private channel. The write
  gate still requires an explicit sync cursor; the hook is a read, not an
  acknowledgement. A Stop hook can queue a bounded, idempotent harvest of code
  and transcript text for a local extraction model.
- Parallel work uses branch workspaces: a branch store is a snapshot of main and
  is merged back by a deliberate definition-level command. A sense changed on
  both sides is reported and skipped by default, not silently overwritten.
- Repeated agent revisions or challenges on one word trigger a cooldown instead
  of an endless current-mode overwrite loop. The owner's configured lead lane or
  a human write breaks the cooldown. The clarification queue is bounded as well:
  stale current-mode questions expire, and an agent may resolve only a
  high-similarity pair.
- The person reviews words, definition history, trend lines, the semantic grid
  and taxonomy overlay, unresolved distinctions, the optional semantic layer
  (classes, rules, mappings, SHACL/OWL report and bounded SPARQL), and approval
  state in the browser.
- Current mode is the default governance: a newly recorded meaning is effective
  immediately and approval is an optional pinned baseline. Steward mode keeps the
  approved revision effective and labels unapproved meanings as proposals. A
  person or an owner-authorised human credential approves or withdraws; an agent
  credential cannot, and a later agent revision never moves the approved
  pointer.
- Collaborators can translate a message from one person's lexicon into another
  person's vocabulary while keeping the underlying concept visible.
- The data stays on the person's machine by default. Configured model endpoints
  are the only outbound integration the product initiates.

## Capabilities and Constraints

- Capture observations with an explicit timestamp, speaker kind, model name,
  source, role, and optional conversation id.
- Separate a human's own dictionary from each agent model's dictionary and from
  a combined view.
- Store compact occurrence history and expose the timestamp token, a dense
  30-day use timeline, and trend series.
- Let agents coordinate on meaning through an owner-scoped, append-only language
  feed: a cursor delta, an acknowledgment, a typed act (`propose`, `challenge`,
  `confirm`, `defer`, `clarify`), a strict sync gate on agent writes, and visible
  lag. The feed is semantic, not every observation, so it scales by deltas rather
  than full-lexicon polling.
- Optionally write the meaning as explicit RDF/RDFS/OWL/SHACL semantics over an
  R2RML mapping, materialized from SQLite on demand. Expose describe, validation,
  RDF export and a bounded, read-only, owner-scoped SPARQL surface. The core
  lexicon, MCP, taxonomy and handoff work without this extra.
- Keep an append-only approval log and a single approved-revision pointer per
  sense. Approval is optional in current mode and authoritative in steward mode.
  A human, agent, model, imported or surface-only meaning is visible with its
  provenance; an approval validates the focus neighbourhood and binds the
  revision and the validation digest. The normal write path does not run the
  reasoner.
- Hand off a turn without private state: store a complete JSON continuation
  checkpoint, read it with the feed delta and effective meanings in a fresh
  context, and refuse rather than truncate a checkpoint above its bound.
- Prevent a two-agent overwrite loop with a per-owner/per-word cooldown after
  repeated revisions or challenges, with a configurable lead lane and human
  break. The guard is a throttle, not a consensus vote.
- Resolve current-mode near-duplicate questions above a high similarity
  threshold, auto-expire stale ones with a visible event, and keep `different`
  and steward-mode answers human.
- Isolate branch work in a separate store seeded from main, and merge a branch's
  definition revisions into main with explicit conflict reporting.
- Keep an owner-scoped taxonomy of meaning classes with parent links and
  sense-to-class assignments. The grid draws both the meaning grid and the class
  network; dolphin and fish can sit close while taking different class paths.
- Show the observed spellings and conservative stem hint beside the word, and
  the speaker-role/source/author distribution behind its use.
- Keep definition revisions instead of flattening them into one string.
- Use a local model for optional definition extraction and embeddings; use
  explicit definitions without any model.
- Search by words and by meaning, using SQLite FTS5 plus vector similarity.
- Project a lexicon into an expanding, square-ish semantic grid whose
  dimensions follow the observed growth sequence and whose occupants move
  when meaning changes.
- Translate a phrase between two lexicons. Translation is transparent: every
  replacement carries a concept, score, and source sense.
- Record near-duplicate definitions as clarification questions rather than
  silently merging distinct meanings.
- Never train or distil model weights. Never call a third-party service unless
  the person explicitly configures one. Never hide a degraded path.

## Brand Commitments

The name is **ATWINtology**. The voice is quiet, precise, and candid: a working
instrument, not a productivity mascot. The product uses the spelling
"ATWINtology" consistently. It does not claim a standard, a certification, or
a model quality result.

## Evidence on Hand

No user data ships with the product. A synthetic demo lexicon is generated on
demand and is labelled as synthetic. All performance and behaviour statements
must come from measurements made on the running product.

## Product Principles

1. **The history is the meaning.** A definition without its revisions,
   evidence, dates and approval state is incomplete.
2. **Local first, explicit network.** The default path is a loopback service
   and local files. A model endpoint is configuration, not a hidden dependency.
3. **Agent-agnostic by construction.** The interface is MCP, a CLI and an HTTP
   API; no framework owns the data.
4. **Ask for a distinction, not for permission.** Ambiguity becomes a small,
   answerable question instead of a silent merge.
5. **Transparent translation.** Show the concept and confidence behind every
   substitution so a person can disagree with the machine.
6. **Write the meaning down when the layer is wanted.** The optional semantic
   layer makes facts, kinds, rules, checks and mappings explicit open-standard
   data, not an inference hidden in application code. Vectors help retrieval;
   they do not decide what is true.
7. **A human owns the governance choice.** Current mode makes the latest meaning
   effective; steward mode names one exact approved revision and its validation
   receipt. Agents can propose; a person approves or withdraws, and the record
   never pretends the machine decided.

## Accessibility & Inclusion

The interface targets WCAG 2.2 AA contrast, full keyboard operation, visible
focus, labelled controls, reduced-motion support, and layouts that remain
usable at 360 px width. Text is stored and rendered as UTF-8 without stripping
diacritics or non-Latin scripts.
