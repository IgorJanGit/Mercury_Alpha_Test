-- Explorer Job Registry Schema
-- Applied by import_to_db.py on first run; also usable as a DDL reference.

CREATE TABLE IF NOT EXISTS jobs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  slug          TEXT UNIQUE NOT NULL,
  url           TEXT UNIQUE NOT NULL,     -- PRIMARY dedup key
  apply_url     TEXT,
  company       TEXT NOT NULL,
  position      TEXT NOT NULL,
  location      TEXT,
  remote        TEXT,
  salary_range  TEXT,
  date_posted   TEXT,
  date_scouted  TEXT,
  source        TEXT,
  search_priority INTEGER,
  status        TEXT NOT NULL DEFAULT 'scouted',
  created_at    TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_jobs_url    ON jobs(url);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

CREATE TABLE IF NOT EXISTS contracts (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  slug             TEXT UNIQUE NOT NULL,
  url              TEXT UNIQUE NOT NULL,   -- PRIMARY dedup key
  job_id           TEXT UNIQUE,            -- Upwork numeric job ID
  client           TEXT NOT NULL,
  title            TEXT NOT NULL,
  budget_type      TEXT,
  budget_low       REAL,
  budget_high      REAL,
  expertise_level  TEXT,
  status           TEXT NOT NULL DEFAULT 'scouted',
  created_at       TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_contracts_url    ON contracts(url);
CREATE INDEX IF NOT EXISTS idx_contracts_job_id ON contracts(job_id);
CREATE INDEX IF NOT EXISTS idx_contracts_status ON contracts(status);

-- Local, user-owned submission outcome/failure data — an alternative to
-- PostHog analytics (which by default flow to the project maintainer's own
-- account, not the user's). Populated by record_submission_event() in
-- scripts/pipeline, which also creates this table lazily at runtime
-- (CREATE TABLE IF NOT EXISTS) — kept here too since this file's purpose is
-- to be a complete DDL reference. Query via `pipeline failures`.
CREATE TABLE IF NOT EXISTS submission_events (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  timestamp         TEXT NOT NULL DEFAULT (datetime('now')),
  session_id        TEXT,
  job_slug          TEXT NOT NULL,
  company           TEXT,
  position          TEXT,
  apply_url         TEXT,
  job_board_domain  TEXT,
  outcome           TEXT NOT NULL,   -- submitted | blocked | closed | failed
  block_reason      TEXT,            -- set only when outcome = 'blocked'
  status_note       TEXT,            -- the status_history note at time of recording
  apply_method      TEXT,
  form_field_count  INTEGER,
  form_page_count   INTEGER,
  batch_num         INTEGER,
  batch_size        INTEGER,
  duration_seconds  INTEGER,
  batch_cost_usd    REAL,
  retry_count       INTEGER,
  is_retry          INTEGER
);
CREATE INDEX IF NOT EXISTS idx_submission_events_outcome ON submission_events(outcome);
CREATE INDEX IF NOT EXISTS idx_submission_events_reason  ON submission_events(block_reason);
CREATE INDEX IF NOT EXISTS idx_submission_events_job     ON submission_events(job_slug);
