# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

A local Python 3.10+ service with SQLite (WAL, FTS5), numeric vectors, and a
zero-build HTML/CSS/JS interface. The command line and HTTP API use the same
engine. No hosted account, browser extension, or required model vendor.

## Users

People who work with one or more AI agents and want their agents to use their
own vocabulary correctly. A second user is the agent itself: it reads and writes
the lexicon through a command or HTTP request without depending on a particular
agent framework. A third user is a collaborator who receives a translated
utterance rendered in their own vocabulary.

## Product Purpose

ATWINtology keeps a private, changing dictionary of how an individual uses
words and how that usage changes over time. It records each use with a
timestamp and context, attaches definitions and local embeddings, builds a
semantic map, and translates meaning between two vocabularies. The product
succeeds when a fresh installation can capture a real conversation, produce a
browsable entry and map position, and translate a custom term for another
person without an external service.

## Positioning

Most dictionaries store a word once. ATWINtology stores the observed life of a
word: its use history, definition revisions, provenance, confidence, and
movement through meaning. Meaning is represented as continuous vector space,
not as a fixed tree or a hand-authored graph. The same mechanism serves human
reading, agent tools, and low-friction cross-person translation.

## Operating Context

- A person works in a chat, coding session, or research session with one or more
  agents. Each turn can be sent to the lexicon with its timestamp and speaker.
- Agents run locally or remotely and write through the same small API. A shell
  command is the smallest integration; no agent-specific protocol is required.
- Agents that work together read each other's language changes from a shared
  cursor feed, acknowledge them, and answer with typed acts grounded in a term or
  sense. A private vocabulary passed outside that feed is the tunnel this design
  removes; the shared record is the update.
- The person reviews words, definition history, trend lines, the semantic grid,
  and unresolved distinctions in the browser.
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
   evidence, and dates is incomplete.
2. **Local first, explicit network.** The default path is a loopback service
   and local files. A model endpoint is configuration, not a hidden dependency.
3. **Agent-agnostic by construction.** The interface is a CLI and an HTTP API;
   no framework owns the data.
4. **Ask for a distinction, not for permission.** Ambiguity becomes a small,
   answerable question instead of a silent merge.
5. **Transparent translation.** Show the concept and confidence behind every
   substitution so a person can disagree with the machine.

## Accessibility & Inclusion

The interface targets WCAG 2.2 AA contrast, full keyboard operation, visible
focus, labelled controls, reduced-motion support, and layouts that remain
usable at 360 px width. Text is stored and rendered as UTF-8 without stripping
diacritics or non-Latin scripts.
