#!/usr/bin/env python3
"""
One-time backfill: populate the submission_events table (in data/explorer.db)
from existing data/jobs/*/job.yaml status_history, so `pipeline failures` has
data to work with immediately instead of only going forward.

Safe to re-run: it TRUNCATEs submission_events first (this table only exists
to mirror job.yaml/history for local analytics — job.yaml stays the source
of truth), so re-running just regenerates the same rows.
"""
import glob
import sqlite3
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "data" / "explorer.db"
JOBS_GLOB = str(REPO_ROOT / "data" / "jobs" / "*" / "job.yaml")

_SUBMISSION_EVENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS submission_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  timestamp TEXT NOT NULL DEFAULT (datetime('now')),
  session_id TEXT,
  job_slug TEXT NOT NULL,
  company TEXT,
  position TEXT,
  apply_url TEXT,
  job_board_domain TEXT,
  outcome TEXT NOT NULL,
  block_reason TEXT,
  status_note TEXT,
  apply_method TEXT,
  form_field_count INTEGER,
  form_page_count INTEGER,
  batch_num INTEGER,
  batch_size INTEGER,
  duration_seconds INTEGER,
  batch_cost_usd REAL,
  retry_count INTEGER,
  is_retry INTEGER
);
CREATE INDEX IF NOT EXISTS idx_submission_events_outcome ON submission_events(outcome);
CREATE INDEX IF NOT EXISTS idx_submission_events_block_reason ON submission_events(block_reason);
CREATE INDEX IF NOT EXISTS idx_submission_events_job_slug ON submission_events(job_slug);
"""

TERMINAL_STATUSES = {"submitted", "blocked", "closed", "failed"}


def job_board_domain(url):
    if not url:
        return None
    try:
        from urllib.parse import urlparse
        netloc = urlparse(url).netloc
        return netloc.replace("www.", "") or None
    except Exception:
        return None


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(_SUBMISSION_EVENTS_SCHEMA)

    dry_run = "--dry-run" in sys.argv
    if not dry_run:
        conn.execute("DELETE FROM submission_events")

    inserted = 0
    skipped = 0

    for path in sorted(glob.glob(JOBS_GLOB)):
        slug = Path(path).parent.name
        try:
            with open(path) as f:
                data = yaml.safe_load(f) or {}
        except Exception as e:
            print(f"  ! failed to parse {path}: {e}", file=sys.stderr)
            skipped += 1
            continue

        status = data.get("status")
        if status not in TERMINAL_STATUSES:
            continue  # scouted/built only — no submission attempt happened yet

        history = data.get("status_history") or []
        # find the history entry that matches the terminal status, for its note/date
        note = None
        for entry in reversed(history):
            if entry.get("status") == status:
                note = entry.get("note")
                break
        if note is None and history:
            note = history[-1].get("note")

        outcome = status
        block_reason = data.get("block_reason") if status == "blocked" else None
        apply_url = data.get("apply_url") or data.get("url")

        row = (
            slug,
            data.get("company"),
            data.get("position"),
            apply_url,
            job_board_domain(apply_url),
            outcome,
            block_reason,
            note,
            data.get("apply_method"),
            data.get("form_field_count"),
            data.get("form_page_count"),
            None,  # batch_num — unknown for historical data
            None,  # batch_size
            None,  # duration_seconds
            None,  # batch_cost_usd
            None,  # retry_count
            0,     # is_retry
        )

        if dry_run:
            print(f"  would insert: {slug} -> {outcome} ({block_reason or ''})")
        else:
            conn.execute(
                """INSERT INTO submission_events
                   (job_slug, company, position, apply_url, job_board_domain,
                    outcome, block_reason, status_note, apply_method,
                    form_field_count, form_page_count, batch_num, batch_size,
                    duration_seconds, batch_cost_usd, retry_count, is_retry)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                row,
            )
        inserted += 1

    if not dry_run:
        conn.commit()
    conn.close()

    print(f"\n{'Would insert' if dry_run else 'Inserted'} {inserted} submission_events rows"
          f" ({skipped} files skipped due to parse errors).")


if __name__ == "__main__":
    main()
