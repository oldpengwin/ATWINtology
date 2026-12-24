-- ATWINtology local store, schema version 7.
-- All timestamps are UTC epoch milliseconds unless a column is explicitly a
-- compact YYYYMMDDHHMM minute string.

CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Durable write-behind queue. The payload contains validated owner/lane
-- fields and (when present) the principal descriptor. The worker processes
-- rows in batches and records one terminal state on each row.
CREATE TABLE inbox (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    lexicon_id TEXT NOT NULL,
    request_key TEXT,
    request_hash TEXT,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'done', 'error')),
    created_at INTEGER NOT NULL,
    started_at INTEGER,
    finished_at INTEGER,
    available_at INTEGER NOT NULL DEFAULT 0,
    lease_token TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT
);

CREATE INDEX idx_inbox_status
    ON inbox (status, created_at);
CREATE INDEX idx_inbox_owner
    ON inbox (owner_id, created_at DESC);
CREATE UNIQUE INDEX idx_inbox_request
    ON inbox (owner_id, request_key) WHERE request_key IS NOT NULL;

CREATE TABLE owners (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE lexicons (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('human', 'agent')),
    model TEXT,
    label TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE UNIQUE INDEX idx_lexicons_unique
    ON lexicons (owner_id, kind, COALESCE(model, ''));

CREATE INDEX idx_lexicons_owner ON lexicons (owner_id);

CREATE TABLE terms (
    id INTEGER PRIMARY KEY,
    lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE,
    norm TEXT NOT NULL,
    display TEXT NOT NULL,
    stem TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE (lexicon_id, norm)
);

CREATE INDEX idx_terms_norm ON terms (norm);
CREATE INDEX idx_terms_lexicon ON terms (lexicon_id);
CREATE INDEX idx_terms_stem ON terms (stem);

CREATE TABLE term_surfaces (
    term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
    surface TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 1,
    first_seen INTEGER NOT NULL,
    PRIMARY KEY (term_id, surface)
) WITHOUT ROWID;

CREATE TABLE senses (
    id INTEGER PRIMARY KEY,
    term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
    current_revision_id INTEGER,
    definition TEXT NOT NULL,
    definition_vector BLOB NOT NULL,
    dim INTEGER NOT NULL,
    source TEXT NOT NULL,
    model TEXT,
    confidence REAL NOT NULL DEFAULT 0.5 CHECK (confidence BETWEEN 0 AND 1),
    usage_count INTEGER NOT NULL DEFAULT 0,
    context_vector BLOB,
    context_count INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    -- The approval pointer is derived from sense_approvals, the append-only
    -- decision log. It names the exact revision a steward approved; a later
    -- agent revision never moves it. A withdrawal clears the pointer.
    approved_revision_id INTEGER REFERENCES sense_revisions(id) ON DELETE SET NULL,
    approved_at INTEGER,
    approved_by TEXT
);

CREATE INDEX idx_senses_term ON senses (term_id);
CREATE INDEX idx_senses_created ON senses (created_at);

CREATE TABLE sense_revisions (
    id INTEGER PRIMARY KEY,
    sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE,
    definition TEXT NOT NULL,
    definition_vector BLOB NOT NULL,
    dim INTEGER NOT NULL,
    source TEXT NOT NULL,
    model TEXT,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    observation_id INTEGER,
    observed_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    accepted INTEGER NOT NULL DEFAULT 1,
    note TEXT
);

CREATE INDEX idx_revisions_sense ON sense_revisions (sense_id, observed_at, id);

CREATE TABLE observations (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE,
    author_kind TEXT NOT NULL CHECK (author_kind IN ('human', 'agent')),
    author_name TEXT NOT NULL,
    model TEXT,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL,
    conversation_id TEXT,
    observed_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    timestamp_token TEXT NOT NULL,
    inbox_id TEXT,
    context_vector BLOB,
    dim INTEGER,
    metadata TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX idx_observations_lexicon_time
    ON observations (lexicon_id, observed_at DESC);
CREATE INDEX idx_observations_owner_time
    ON observations (owner_id, observed_at DESC);
CREATE UNIQUE INDEX idx_observations_inbox
    ON observations (inbox_id) WHERE inbox_id IS NOT NULL;

CREATE TABLE sense_vector_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    sense_id INTEGER NOT NULL
);

CREATE TABLE occurrences (
    id INTEGER PRIMARY KEY,
    observation_id INTEGER NOT NULL REFERENCES observations(id) ON DELETE CASCADE,
    term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
    sense_id INTEGER REFERENCES senses(id) ON DELETE SET NULL,
    raw TEXT NOT NULL,
    count INTEGER NOT NULL CHECK (count > 0),
    timestamp_token TEXT NOT NULL,
    observed_at INTEGER NOT NULL,
    context TEXT NOT NULL,
    similarity REAL,
    assigned_by TEXT NOT NULL
);

CREATE INDEX idx_occurrences_term_time ON occurrences (term_id, observed_at DESC);
CREATE INDEX idx_occurrences_observation ON occurrences (observation_id);
CREATE INDEX idx_occurrences_sense ON occurrences (sense_id);

CREATE TABLE term_minutes (
    term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
    minute TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (term_id, minute)
) WITHOUT ROWID;

CREATE INDEX idx_term_minutes_minute ON term_minutes (minute);

CREATE TABLE term_stats (
    term_id INTEGER PRIMARY KEY REFERENCES terms(id) ON DELETE CASCADE,
    count INTEGER NOT NULL DEFAULT 0,
    first_seen INTEGER,
    last_seen INTEGER,
    updated_at INTEGER NOT NULL
);

CREATE TABLE clarifications (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE,
    a_sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE,
    b_sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'dismissed')),
    resolution TEXT CHECK (resolution IN ('same', 'different', NULL)),
    note TEXT,
    created_at INTEGER NOT NULL,
    resolved_at INTEGER,
    CHECK (a_sense_id < b_sense_id)
);

CREATE UNIQUE INDEX idx_clarifications_pair
    ON clarifications (a_sense_id, b_sense_id)
    WHERE status = 'open';
CREATE INDEX idx_clarifications_owner_status
    ON clarifications (owner_id, status, created_at DESC);

CREATE TABLE sense_relations (
    id INTEGER PRIMARY KEY,
    a_sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE,
    b_sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('equivalent', 'contrast')),
    note TEXT,
    created_at INTEGER NOT NULL,
    CHECK (a_sense_id < b_sense_id),
    UNIQUE (a_sense_id, b_sense_id, kind)
);

-- A shared hierarchy of meanings. Classes are owner-scoped; a sense can be a
-- member of more than one class, so the grid can show both the hierarchy path
-- and the shared-class ropes between words.
CREATE TABLE taxonomy_classes (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    norm TEXT NOT NULL,
    parent_id INTEGER REFERENCES taxonomy_classes(id) ON DELETE SET NULL,
    description TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE (owner_id, norm)
);

CREATE INDEX idx_taxonomy_classes_owner
    ON taxonomy_classes (owner_id, id);

CREATE TABLE sense_classes (
    sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE,
    class_id INTEGER NOT NULL REFERENCES taxonomy_classes(id) ON DELETE CASCADE,
    source TEXT,
    confidence REAL NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    created_at INTEGER NOT NULL,
    PRIMARY KEY (sense_id, class_id)
) WITHOUT ROWID;

CREATE INDEX idx_sense_classes_class
    ON sense_classes (class_id);

CREATE TABLE embedding_cache (
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    kind TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (provider, model, kind, sha256)
);

CREATE VIRTUAL TABLE sense_fts USING fts5(
    term,
    definition,
    lexicon_id UNINDEXED,
    term_id UNINDEXED,
    tokenize = 'porter unicode61 remove_diacritics 2'
);

-- Scoped client credentials. Plaintext tokens are never stored; the CLI shows
-- a token once and keeps only its SHA-256 digest.
CREATE TABLE credentials (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('human', 'agent')),
    model TEXT,
    label TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    token_prefix TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_used_at INTEGER,
    revoked_at INTEGER,
    CHECK ((kind = 'agent' AND model IS NOT NULL) OR (kind = 'human' AND model IS NULL))
);

CREATE INDEX idx_credentials_owner ON credentials (owner_id, created_at);

-- Append-only semantic delta for agents. A language event is written in the
-- same transaction as the sense, clarification, relation, or act it describes.
CREATE TABLE language_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    term_id INTEGER,
    sense_id INTEGER,
    revision_id INTEGER,
    actor_kind TEXT,
    actor_model TEXT,
    actor_credential_id TEXT,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL
);

CREATE INDEX idx_language_events_owner
    ON language_events (owner_id, seq);

CREATE INDEX idx_language_events_term_time
    ON language_events (owner_id, term_id, created_at);

-- Directed, typed language acts between agents. An act is grounded in a
-- term/sense, recorded in the language feed, and never a free-form chat channel.
CREATE TABLE language_acts (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    event_seq INTEGER NOT NULL,
    from_lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE,
    from_credential_id TEXT,
    from_kind TEXT NOT NULL,
    from_model TEXT,
    to_owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    to_model TEXT,
    to_client_id TEXT,
    term_id INTEGER NOT NULL,
    sense_id INTEGER,
    kind TEXT NOT NULL
        CHECK (kind IN ('propose', 'challenge', 'confirm', 'defer', 'clarify')),
    text TEXT,
    reply_to TEXT,
    request_key TEXT,
    created_at INTEGER NOT NULL
);

CREATE INDEX idx_language_acts_owner
    ON language_acts (owner_id, created_at DESC);
CREATE UNIQUE INDEX idx_language_acts_request
    ON language_acts (owner_id, from_credential_id, request_key)
    WHERE request_key IS NOT NULL;

-- Last language cursor each agent instance has acknowledged. One credential may
-- run several independent agents under different client ids.
CREATE TABLE agent_cursors (
    credential_id TEXT NOT NULL,
    client_id TEXT NOT NULL,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    cursor_seq INTEGER NOT NULL DEFAULT 0,
    last_seen_at INTEGER NOT NULL,
    acked_at INTEGER,
    PRIMARY KEY (credential_id, client_id)
);

CREATE INDEX idx_agent_cursors_owner
    ON agent_cursors (owner_id, last_seen_at DESC);

CREATE INDEX idx_agent_cursors_credential
    ON agent_cursors (credential_id);

-- Steward decisions over definition revisions. An approval names the immutable
-- revision it binds; a withdrawal is its own event rather than a missing row.
CREATE TABLE sense_approvals (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    sense_id INTEGER NOT NULL REFERENCES senses(id) ON DELETE CASCADE,
    revision_id INTEGER REFERENCES sense_revisions(id) ON DELETE CASCADE,
    decision TEXT NOT NULL DEFAULT 'approve'
        CHECK (decision IN ('approve', 'withdraw')),
    approver TEXT NOT NULL,
    note TEXT,
    validation_digest TEXT,
    validation_triples INTEGER,
    created_at INTEGER NOT NULL,
    CHECK (
        (decision = 'approve' AND revision_id IS NOT NULL)
        OR (decision = 'withdraw' AND revision_id IS NULL)
    )
);

CREATE INDEX idx_approvals_sense
    ON sense_approvals (owner_id, sense_id, id DESC);

CREATE INDEX idx_approvals_owner
    ON sense_approvals (owner_id, created_at DESC);

-- A term-level cooldown after repeated agent revisions/challenges. The lock is
-- shared by all lanes because the same word has a different term id per lane.
CREATE TABLE term_contentions (
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    term_norm TEXT NOT NULL,
    locked_until INTEGER,
    incident_count INTEGER NOT NULL DEFAULT 0,
    last_incident_at INTEGER,
    last_cleared_at INTEGER,
    last_actor_kind TEXT,
    last_actor_model TEXT,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (owner_id, term_norm)
) WITHOUT ROWID;

-- A continuation checkpoint for an agent handoff. The state is stored whole or
-- refused; it is never silently truncated. The language cursor names the feed
-- position the leaving agent observed, so the next agent can read the delta.
CREATE TABLE handoffs (
    id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    lexicon_id TEXT NOT NULL REFERENCES lexicons(id) ON DELETE CASCADE,
    credential_id TEXT,
    client_id TEXT,
    actor_kind TEXT,
    actor_model TEXT,
    state TEXT NOT NULL,
    state_digest TEXT NOT NULL,
    state_bytes INTEGER NOT NULL,
    cursor_seq INTEGER NOT NULL,
    note TEXT,
    created_at INTEGER NOT NULL
);

CREATE INDEX idx_handoffs_owner
    ON handoffs (owner_id, id DESC);

-- The mapping view: one sense row with the term and lane it belongs to. The
-- mapping to RDF must resolve a sense to its term's lane in one hop; the view
-- keeps that join in SQL where the data lives.
CREATE VIEW v_sense_index AS
SELECT
    s.id,
    s.term_id,
    s.current_revision_id,
    s.definition,
    s.source,
    s.model,
    s.confidence,
    s.usage_count,
    s.created_at,
    s.updated_at,
    s.first_seen,
    s.last_seen,
    s.approved_revision_id,
    s.approved_at,
    s.approved_by,
    t.norm AS term_norm,
    t.display AS term_display,
    t.stem AS term_stem,
    t.lexicon_id AS lexicon_id,
    l.kind AS lexicon_kind,
    l.model AS lexicon_model,
    l.label AS lexicon_label
FROM senses s
JOIN terms t ON t.id = s.term_id
JOIN lexicons l ON l.id = t.lexicon_id;
