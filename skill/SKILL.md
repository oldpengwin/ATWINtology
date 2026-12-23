---
name: atwintology
description: Keep a private, evolving dictionary of how this person and their agents use words. Use when the user mentions their own terms, wants an agent to remember a definition, wants a message translated into another person's vocabulary, or needs to inspect how a word's meaning has changed.
---

# ATWINtology

ATWINtology is a local language layer. It records utterances with timestamps,
keeps separate dictionaries for a human and for each agent model, derives
definition history and embeddings, and maps each word onto a growing semantic
grid. Use it through the `atwintology` command or its local HTTP API. Do not
write a second storage format.

## The rule of the lanes

Every write belongs to exactly one lane.

- The person's own words go to `human:<owner>`.
- Your words go to `agent:<owner>:<model>`, where `<model>` is your actual
  model id. Keep it stable across sessions.
- A combined or "collated" view is read-only. Never write a definition into
  someone else's lane.
- A scoped credential is authoritative. If the endpoint has one, never supply
  an `author_kind`, `owner`, or `model` that contradicts it. The server will
  reject the contradiction.

## Capture after a turn

Read the transcript and send the relevant utterances. Prefer exact text,
including slang and code identifiers. Use the event time when it is known.

```sh
atwintology ingest \
  --owner <owner> \
  --text "<exact human utterance>" \
  --author human \
  --role user \
  --source chat
```

For your own reply:

```sh
atwintology ingest \
  --owner <owner> \
  --text "<exact assistant reply>" \
  --author agent \
  --model <your-model-id> \
  --role assistant \
  --source chat
```

Every ingest writes a new observation with a new timestamp; there is no
automatic duplicate check. Do not resend the same turn.

If you can state a definition that the exchange supports, attach it. This is
cheaper and more accurate than asking a second model to infer it.

```sh
atwintology ingest \
  --owner <owner> \
  --text "Use gabagoo to clear the backlog." \
  --author human \
  --definition "gabagoo=spawn twenty agents and assign each one a task"
```

Definitions must be short, specific to this speaker, and grounded in what was
said. Do not invent a meaning, do not repeat a dictionary entry, and do not
mark a guess as a fact. If the meaning is unclear, omit the definition; the
term will be marked provisional and can be clarified later.

Use `--extract` only when the user has asked for automatic definition
extraction. It sends the utterance to the configured local model. Leave it off
for bulk agent traffic.

When the person sharpens an existing meaning, grow that sense instead of
silently forking it:

```sh
atwintology define rigorous "thorough, verifiable and repeatable" \
  --owner alex --mode update
```

Default to `--mode update` in conversation. Use `--mode new` only when the
word has a genuinely distinct second sense; the result carries the new
`sense_id`. The API takes the same `mode` and `sense_id` fields.

### JSON and batch form

For multiple turns or fields the CLI cannot express, use the API or a JSON
file:

```json
{
  "observations": [
    {
      "owner": "alex",
      "text": "Review the trace, then ship.",
      "author_kind": "human",
      "author_name": "Alex",
      "role": "user",
      "source": "chat",
      "observed_at": "2026-12-22T09:00:00Z",
      "definitions": [
        {"term": "trace", "definition": "the recorded path of a run", "confidence": 0.9}
      ]
    }
  ]
}
```

```sh
atwintology ingest --file turns.json --json
```

## Look something up

Use the narrowest view that answers the question.

```sh
atwintology look rigorous --owner alex --scope human
atwintology look rigorous --owner alex --scope collated
atwintology search "checks that stop a bad path" --owner alex
atwintology terms --owner alex --scope collated --sort recent
```

- `look` returns every sense, revision, evidence snippet, timestamp token, the
  dense 30-day use timeline, pragmatics (speaker role, source, author/model),
  stem/observed forms, and relations for a term. Read the provenance before
  relying on a definition.
- `search` fuses exact/lexical matches with semantic neighbours. The result
  carries the source and confidence.
- `terms` browses by usage, recency, or spelling.
- A definition with `source: "surface"` is provisional. It is a held place for
  the word, not a meaning. Do not translate with it.

## Translate

```sh
atwintology translate --from alex --to sam --text "Gabagoo the backlog."
```

Use a selector when the view is not the human lane:

- `alex` means `human:alex`
- `human:alex`
- `agent:alex:<model>`
- `collated:alex` or `collated:alex:<model>`

Translation returns the rewritten text plus the ordered concepts and every
mapping with its score. Preserve the output's unmapped terms. If a mapping is
below the threshold it will be left as the source word rather than guessed.

## Distinctions

When two definitions in one lexicon are nearly identical, the system opens a
clarification question. Agents may read the queue but cannot answer on the
person's behalf.

```sh
atwintology clarify list --owner alex
```

Surface the question to the person with both definitions and let them decide
whether the terms are the same or different. Their answer becomes a relation:
`equivalent` or `contrast` with a note. Do not silently merge the terms.

## HTTP form

If the CLI is not on PATH, call the local service:

```
POST http://127.0.0.1:8755/api/v1/ingest
Content-Type: application/json
Authorization: Bearer <token-if-configured>
```

Endpoints are under `/api/v1`: `ingest`, `define`, `terms`, `term`, `search`
through `terms?q=`, `grid`, `translate`, `clarifications`, `credentials`,
`overview`, `observations`, `status`. Successful writes return JSON with the
observation and lexicon ids. Errors use:

```json
{"error": {"code": "invalid_request", "message": "...", "hint": "..."}}
```

## Safety and privacy

- The store is local by default. Do not forward its contents to an external
  service, model, or website unless the person explicitly asks.
- The embedding space is pinned to the store. Do not change the embedding
  provider or model to make a quick test. If the space must change, the local
  service is stopped and `atwintology reindex` runs as a deliberate maintenance
  task; no agent should start that while people are using the ledger.
- Do not write another person's lexicon. Use a scoped credential when one is
  configured; an agent credential can only write its own model lane.
- Do not ask for the master token. A locally issued agent token is enough.
- Treat the lexicon as evidence, not as a verdict. It records what was said
  and when; it does not prove what the speaker believes.
- If a tool call fails, report the fixed error code and hint. Do not retry a
  potentially ambiguous write more than once.
