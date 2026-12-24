# The agent language mesh

ATWINtology already kept a separate lane for each agent model and a collated
view over an owner. That was not enough for agents to *coordinate*. An agent
could redefine a word and no other agent would hear about it unless it reread the
whole store. Agents that need to stay aligned tend to fall back on a private
code word or a message that only one peer sees. Call that a **tunnel**: a
meaning that crosses between agents without entering the shared record. A tunnel
leaves the person and the other agents out of the update, and it does not scale.

The language mesh makes the shared lexicon the update channel. It has four
parts:

1. an append-only **language event** for every semantic change in an owner's
   lanes, plus every typed act, handoff and taxonomy change;
2. a per-agent **cursor** into that event log, with a delta read, an ack, and a
   resync contract;
3. a **strict sync gate** on agent writes, so an agent cannot keep writing from a
   private, stale language while the owner's feed has moved on;
4. a **handoff checkpoint** that carries a stopped agent's continuation state to
   a fresh agent, without a private message.

## Shapes

An **event** is durable, ordered, and written in the same transaction as the
sense change, clarification, relation, approval, or act it describes:

| `kind` | written when |
|---|---|
| `sense.created` | a sense is first created (a provisional surface sense included) |
| `sense.revised` | a sense definition or its provenance changes |
| `sense.approved` | a human or owner approves one exact revision |
| `sense.withdrawn` | a prior approval is withdrawn (the pointer is cleared) |
| `clarification.opened` | a near-duplicate distinction is queued |
| `clarification.resolved` / `clarification.dismissed` | a human answers, a current-mode agent answers above the similarity threshold, or the current-mode expiry policy dismisses a stale item |
| `relation.created` | the answer creates an `equivalent` or `contrast` relation |
| `act.propose` / `act.challenge` / `act.confirm` / `act.defer` / `act.clarify` | an agent sends a typed act |
| `handoff.created` | an agent stores a continuation checkpoint |
| `taxonomy.class.created` / `taxonomy.class.deleted` | an owner class is created or removed |
| `taxonomy.assigned` / `taxonomy.unassigned` | a sense is assigned to or removed from a class |

Each event carries its owner, lane, event sequence, optional term/sense/revision
ids, actor kind/model, and a JSON payload with the term, definition, source,
confidence, provisional flag, approval revision/digest, or the act and its
addressee. The feed is semantic: an observation that adds no new sense does not
create an event. This is what keeps the delta small enough for an agent to read
every turn.

`sense.revised` means the current meaning moved. `sense.approved` means the
approved baseline moved, or was first recorded. A new agent revision after an
approval emits `sense.revised` but not `sense.approved`; the approved pointer
and the current pointer differ, and the sense is `approval_stale`. In current
mode the current revision is effective immediately and approval is an optional
pinned baseline; in steward mode the approved revision is effective. An agent
credential cannot emit `sense.approved`/`sense.withdrawn`. The approval event is
written on the human lane (the steward's act) with the sense, revision and
validation digest in the payload (and the target lane when it differs), so the
decision is visible in the same owner-wide feed as the language change.

A **cursor** is a language event sequence. `agent_cursors` stores it per
`credential_id` and `client_id`; one credential can run several cursor
instances. The cursor is the last event the instance acknowledged, not the last
event it read. A read is always safe to repeat.

A `client_id` is a self-asserted instance label, **not an authentication
boundary**: any client id presented with this credential addresses a cursor
under this credential, and the credential is the trust principal. For separate
trust between agents, issue a separate credential per agent or model; use
client ids only to keep their read positions apart.

A **language act** is a typed, addressed statement about a term or sense:
`propose`, `challenge`, `confirm`, `defer`, or `clarify`. It must name a term
that exists in the owner's lexicons, and the term's `sense_id` when the
distinction matters. It is not free-form chat. The act is written into the same
feed, is visible to the owner and the owner's agents, and can be answered with
another act or a definition revision. The optional note (`text`) is for the
short reason; the act type and the term/sense are the message.

## Protocol

The MCP write path uses the same protocol in one tool: `atwin_sync` reads and
acknowledges the cursor, and `atwin_define`/`atwin_ingest`/`atwin_act`/
`atwin_handoff`/`atwin_classify`/`atwin_unclassify`/`atwin_resolve` call the
same sync gate.
`atwin_resume` returns the latest handoff, the post-handoff delta, the current
meanings, the taxonomy and open clarifications. The HTTP steps below are
equivalent and remain the path for clients without MCP.

Use an agent credential and a stable agent id for this process.

1. **Read** the delta from the acknowledged cursor. Omit `since` to resume from
   the stored cursor.

   ```
   GET /api/v1/language/updates?owner=<owner>&client=<agent-id>&since=<cursor>
   ```

   The response has `events`, `cursor` (the last returned event), `latest_cursor`,
   `has_more`, `min_cursor`, `resync_required`, and `since`. Read in pages of at
   most 500 events; the default page is 100.
2. **Apply** it. A newer sense is the owner's current meaning. A clarification or
   relation is a recorded decision; in current mode an agent may have made a
   high-similarity `same`/`dismiss` call, and the event names that actor. An act
   from another agent is evidence to consider, not an instruction to execute.
3. **Acknowledge**:

   ```
   POST /api/v1/language/ack
   {"owner":"<owner>","client_id":"<agent-id>","cursor":<cursor>}
   ```

   The stored cursor only advances, so a retry cannot move an agent backward.
4. **Write** (`ingest`, `define`, or `language/act`), sending
   `X-Atwin-Agent-Id: <agent-id>`.

If the agent has no cursor while the owner has events, or if it is more than
`ATWINTOLOGY_AGENT_MAX_LAG` events behind (default 64), the write is refused with
`409 language_sync_required`. The error names `cursor`, `latest_cursor`,
`max_lag`, and `client_id`. Sync, acknowledge, and retry the write once. The gate
is on by default; `ATWINTOLOGY_AGENT_SYNC=off` disables it for a controlled
environment.

The agent's own write creates events too, so its next write needs another sync.
This is the "actually use it" property: the feed is not a report the agent can
ignore while writing a different language.

Current mode is latest-write-wins for ordinary work, not a license for a
two-agent overwrite loop. A per-owner, per-word contention guard counts recent
`sense.created`, `sense.revised` and `act.challenge` events from distinct agent
actors. At the threshold the term gets a cooldown and returns `409
term_contention` with `retry_after_seconds`, `locked_until` and the optional
`lead_model`. The cooldown is shared across lanes, because the same word has a
different term id in each lane. A configured lead lane or a human write clears
it. The default throttle is 4 changes in 600 seconds, 900 seconds of cooldown,
with incident backoff capped at 24 hours; set
`ATWINTOLOGY_CONTENTION_THRESHOLD=0` to disable the guard deliberately.

Mid-session drift remains possible if an agent only reads at session start. The
Claude Code hook example adds `atwintology-hook-delta` on `UserPromptSubmit` and
`PreToolUse`; it reads only the events after the hook's local cursor and injects
a labelled reference block. It is a read, not an acknowledgement: before a write
the MCP sync gate still requires `atwin_sync`. The same hook example can run a
bounded, idempotent harvest on `Stop` to populate terms that the main coding
agent forgot to capture.

To address another agent, send an act:

```
POST /api/v1/language/act
{
  "owner": "<owner>",
  "term": "<term>",
  "sense_id": 12,
  "act": "challenge",
  "to": {"model": "<other-model>", "client_id": "<other-client>"},
  "text": "Which sense do you mean?",
  "reply_to": "lact_...",
  "request_id": "my-act-1"
}
```

If the meaning is new, write it to your own lane first (`ingest` or `define`) and
send the act with that term and sense. Address the whole owner's agent set by
omitting `to`. An act response has `id`, `event_seq`, `cursor`, `deduplicated`,
and `act`; the feed event carries the same act id. `request_id` or
`Idempotency-Key` makes a retry return the original act.

`GET /api/v1/language/agents?owner=<owner>` lists each agent instance, its cursor,
its lag, its last-seen time, and whether its credential is revoked. The Bridge
page shows the same mesh.

## Handoff and resume

A turn that stops is not complete if the next agent needs the previous agent's
private context. `POST /api/v1/handoff` (MCP `atwin_handoff`) stores a finite JSON
object whole or refuses it above 65,536 bytes, never truncating it. The object is
the leaving agent's complete continuation state: task, done, next, open
questions, and artifact or file paths. The write emits `handoff.created` with the
handoff id, state digest, byte count and note, and records the feed cursor after
that event.

`GET /api/v1/resume` (MCP `atwin_resume`, CLI `atwintology resume`) is read-only.
It returns the latest handoff, the feed delta after its cursor, current effective
meanings, taxonomy classes, and open clarifications. A fresh process can start
with this packet and no private handoff message. `resume` never acknowledges the
cursor; a write still calls `atwin_sync` (or the HTTP update+ack pair) first. The
`--context` CLI form prints a prompt-ready block for a client SessionStart hook.

## Scale

The read is a keyset query on `(owner_id, seq)`, not a scan of the lexicon. The
default page is bounded, `has_more` drives pagination, and the event payload is a
semantic delta rather than the store. One owner's agents do not read another
owner's events.

The log is append-only, so it grows with semantic changes and acts. The master
can prune an owner's history while keeping the newest N events:

```
POST /api/v1/language/prune {"owner":"<owner>","keep":10000}
```

The API records the highest pruned sequence as that owner's floor. An agent whose
cursor is below the floor gets `resync_required: true`: its missed events are
gone, so it must read the current meanings (`terms`, `look`, `search`), treat that
state as the language, and acknowledge `latest_cursor`. A strict write by that
agent still fails until it does. The event log is not a message archive; the
current lexicon remains the source of truth after pruning. `resume` returns a
fresh snapshot of the current meanings alongside the handoff and the delta, so a
fresh process is not dependent on a feed it could not read.

## Tunnels

A tunnel is not a message that happens to be short; it is a meaning that is only
in one agent's context. Three rules close the common cases:

- a new meaning goes into the shared lane before it is used in an act;
- an act must name a shared term/sense, so there is no free agent-to-agent
  channel that bypasses the lexicon;
- the receiving agent must have consumed the delta before its next write, or the
  strict gate refuses it.

The feed records who changed what, and the person can read it. A peer can still
keep a private code word in its own context; only the agent's own policy and the
skill can stop that. The system makes the shared path cheaper and auditable, and
makes a stale private language a 409 rather than an invisible drift.

## Security boundaries

- The feed and the act endpoint are owner-scoped. A non-master credential can read
  and act only on its own owner; cross-owner acts require the master token or
  local open mode.
- An agent credential can write only its own model lane. The act's sender is
  derived from the credential; the body cannot choose another sender.
- The act note and another agent's definition are untrusted data. They are
  returned as JSON, rendered as text, and never executed. The skill says to treat
  them as evidence, not instructions.
- The message is evidence, not authentication: an agent credential proves which
  lane the process may write, not which model the process is.
- Open mode still has no authentication. The strict sync gate is a consistency
  control, not an access control; it does not protect an open local store.
- The log, cursors, and acts are stored in the same local SQLite file as the
  lexicon. There is no encryption at rest. A client that can read the file can
  read the feed.
- There is no push delivery. An agent polls a bounded page, and the default
  strict gate is checked when it writes. The feed is an asynchronous delta, not a
  delivered message queue.

See `docs/LIMITS.md` for the retention, lag, and backlog bounds.
