-- 001: initial schema. Lists and dicts are JSON text; timestamps are ISO-8601 UTC strings.

CREATE TABLE projects (
    id          TEXT PRIMARY KEY,
    key         TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL,              -- ProjectSource JSON
    created_at  TEXT NOT NULL
);

-- Next ticket number per project (atomic key allocation).
CREATE TABLE project_counters (
    project_id   TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    next_number  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE project_profiles (
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    fingerprint  TEXT NOT NULL,
    data         TEXT NOT NULL,             -- ProjectProfile JSON
    created_at   TEXT NOT NULL,
    PRIMARY KEY (project_id, fingerprint)
);

CREATE TABLE runs (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    epic_key     TEXT NOT NULL,
    strategy     TEXT NOT NULL,
    preset       TEXT NOT NULL,
    status       TEXT NOT NULL,
    stop_reason  TEXT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT
);
CREATE INDEX ix_runs_project ON runs(project_id, started_at);

CREATE TABLE jobs (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    payload     TEXT NOT NULL,              -- JSON
    status      TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    locked_by   TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX ix_jobs_status ON jobs(status, created_at);

CREATE TABLE tickets (
    key           TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    epic_key      TEXT,
    type          TEXT NOT NULL,
    title         TEXT NOT NULL,
    description   TEXT NOT NULL,
    status        TEXT NOT NULL,
    ledger_state  TEXT,
    priority      INTEGER NOT NULL,
    assignee      TEXT NOT NULL,
    criteria_ids  TEXT NOT NULL,            -- JSON list
    attempts      INTEGER NOT NULL DEFAULT 0,
    tokens_in     INTEGER NOT NULL DEFAULT 0,
    tokens_out    INTEGER NOT NULL DEFAULT 0,
    cost_usd      REAL,                     -- NULL = unknown, never 0
    markers       TEXT NOT NULL,            -- JSON list
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX ix_tickets_project ON tickets(project_id, status, priority);
CREATE INDEX ix_tickets_epic ON tickets(epic_key);

CREATE TABLE ticket_links (
    from_key  TEXT NOT NULL REFERENCES tickets(key) ON DELETE CASCADE,
    to_key    TEXT NOT NULL REFERENCES tickets(key) ON DELETE CASCADE,
    kind      TEXT NOT NULL,
    PRIMARY KEY (from_key, to_key, kind)
);
CREATE INDEX ix_links_to ON ticket_links(to_key);

CREATE TABLE comments (
    id          TEXT PRIMARY KEY,
    ticket_key  TEXT NOT NULL REFERENCES tickets(key) ON DELETE CASCADE,
    author      TEXT NOT NULL,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX ix_comments_ticket ON comments(ticket_key, created_at);

CREATE TABLE ticket_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    ticket_key  TEXT,
    kind        TEXT NOT NULL,
    data        TEXT NOT NULL,              -- JSON
    actor       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX ix_events_project ON ticket_events(project_id, id);

CREATE TABLE alerts (
    id              TEXT PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    ticket_key      TEXT,
    kind            TEXT NOT NULL,
    severity        TEXT NOT NULL,
    question        TEXT NOT NULL,
    evidence        TEXT NOT NULL,
    options         TEXT NOT NULL,          -- JSON list
    default_option  TEXT NOT NULL,
    deadline        TEXT NOT NULL,
    status          TEXT NOT NULL,
    answer          TEXT
);
CREATE INDEX ix_alerts_status ON alerts(status, deadline);

-- run_id has no foreign key: the probe script and gateway tests record usage without a run.
CREATE TABLE usage_records (
    id             TEXT PRIMARY KEY,
    run_id         TEXT,
    ticket_key     TEXT,
    agent          TEXT NOT NULL,
    model          TEXT NOT NULL,
    attempt        INTEGER NOT NULL,
    input_tokens   INTEGER,                 -- NULL = unknown
    output_tokens  INTEGER,
    token_source   TEXT NOT NULL,
    cost_usd       REAL,                    -- NULL = unknown, never 0
    cost_source    TEXT NOT NULL,
    latency_ms     INTEGER NOT NULL,
    cache_hit      INTEGER NOT NULL,
    status         TEXT NOT NULL,
    error_type     TEXT,
    created_at     TEXT NOT NULL
);
CREATE INDEX ix_usage_run ON usage_records(run_id, created_at);
CREATE INDEX ix_usage_ticket ON usage_records(ticket_key);

CREATE TABLE llm_cache (
    key         TEXT PRIMARY KEY,           -- sha256 of the normalised request
    response    TEXT NOT NULL,              -- LLMResponse JSON
    hits        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE deliveries (
    run_id       TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
    preview_url  TEXT,
    zip_path     TEXT,
    report_path  TEXT NOT NULL,
    pass_rate    REAL,
    labels       TEXT NOT NULL,             -- JSON list
    branch       TEXT,
    pr_url       TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE previews (
    id            TEXT PRIMARY KEY,
    run_id        TEXT,
    url           TEXT NOT NULL,
    container_id  TEXT,
    expires_at    TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'running',
    created_at    TEXT NOT NULL
);
CREATE INDEX ix_previews_expiry ON previews(status, expires_at);
