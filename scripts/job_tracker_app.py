#!/usr/bin/env python3
"""FastAPI job tracker dashboard for Mercury.

Run from the repo root with:

    .venv/bin/uvicorn job_tracker_app:app --app-dir scripts --reload
"""

from __future__ import annotations

import csv
import html
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
JOBS_DIR = DATA_DIR / "jobs"
DB_PATH = DATA_DIR / "explorer.db"
SCHEMA_PATH = DATA_DIR / "schema.sql"
LOGS_DIR = ROOT_DIR / "scripts" / "logs"
KNOWLEDGE_DIR = ROOT_DIR / "knowledge"

# Load .env manually (same approach as scripts/pipeline). Needed because this
# app is normally launched directly via `uvicorn job_tracker_app:app`, which
# does not go through scripts/pipeline's own .env loading — without this,
# OLLAMA_API_URL/OLLAMA_MODEL below silently fall back to their hardcoded
# defaults no matter what .env says.
_env_path = ROOT_DIR / ".env"
if _env_path.exists():
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _key, _val = _line.split("=", 1)
                os.environ.setdefault(_key.strip(), _val.strip())

app = FastAPI(title="Mercury Job Tracker", version="1.1.0")
SLUG_RE = re.compile(r"[^a-z0-9]+")
APPLICATION_STAGES: tuple[str, ...] = (
  "not_started",
  "resume_customizing",
  "applying",
  "applied",
  "assessment",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
)
APPLICATION_STAGE_LABELS: dict[str, str] = {
  "not_started": "Not started",
  "resume_customizing": "Resume customizing",
  "applying": "Applying",
  "applied": "Applied",
  "assessment": "Assessment",
  "interview": "Interview",
  "offer": "Offer",
  "rejected": "Rejected",
  "withdrawn": "Withdrawn",
}
DEFAULT_APPLICATION_STAGE = "not_started"


class JobCreate(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    position: str = Field(min_length=1, max_length=250)
    url: str | None = Field(default=None, max_length=500)
    location: str | None = Field(default="", max_length=200)
    remote: str | None = Field(default="", max_length=100)
    salary_range: str | None = Field(default="", max_length=120)
    source: str | None = Field(default="manual", max_length=100)
    notes: str | None = Field(default="", max_length=2000)


class SubmissionRecord(BaseModel):
    job_ref: str = Field(min_length=1, max_length=500)
    submitted_at: str | None = Field(default=None, max_length=50)
    submitted_via: str | None = Field(default="", max_length=120)
    confirmation_number: str | None = Field(default="", max_length=120)
    notes: str | None = Field(default="", max_length=2000)


class ApplicationDetailRecord(BaseModel):
    job_ref: str = Field(min_length=1, max_length=500)
    modified_resume_file: str | None = Field(default="", max_length=500)
    modified_resume_notes: str | None = Field(default="", max_length=3000)
    form_question: str = Field(min_length=1, max_length=4000)
    answer_text: str = Field(min_length=1, max_length=8000)
    notes: str | None = Field(default="", max_length=3000)


class ApplicationStageRecord(BaseModel):
    job_ref: str = Field(min_length=1, max_length=500)
    application_stage: str = Field(min_length=1, max_length=60)


class AutoApplyLinkRequest(BaseModel):
  url: str = Field(min_length=8, max_length=1000)
  company: str | None = Field(default="", max_length=200)
  position: str | None = Field(default="", max_length=250)


class ManualAssistRequest(BaseModel):
    question: str = Field(min_length=5, max_length=8000)
    job_ref: str | None = Field(default="", max_length=500)
    context: str | None = Field(default="", max_length=8000)


class PipelineRunRequest(BaseModel):
    stage: str = Field(min_length=1, max_length=20)   # "scout" | "build" | "submit"
    keywords: str | None = Field(default="", max_length=300)
    location: str | None = Field(default="", max_length=200)


class ProfileSectionSave(BaseModel):
    section: str = Field(min_length=1, max_length=100)   # "profile", "skills", "experience/<slug>", "projects/<slug>"
    yaml_content: str = Field(min_length=0, max_length=100_000)


def _knowledge_path(section: str) -> Path:
    """Resolve a safe path inside KNOWLEDGE_DIR for a given section key."""
    # Allowed top-level keys + sub-dirs
    allowed = {"profile", "skills", "personality"}
    parts = section.strip("/").split("/")
    if not parts:
        raise HTTPException(status_code=400, detail="Empty section")
    if parts[0] not in allowed and parts[0] not in {"experience", "projects"}:
        raise HTTPException(status_code=400, detail=f"Unknown section: {parts[0]}")

    if parts[0] in allowed:
        path = KNOWLEDGE_DIR / f"{parts[0]}.yaml"
    elif len(parts) == 2:
        path = KNOWLEDGE_DIR / parts[0] / f"{parts[1]}.yaml"
    else:
        raise HTTPException(status_code=400, detail="Invalid section path")

    # Guard: stay inside KNOWLEDGE_DIR
    try:
        path.resolve().relative_to(KNOWLEDGE_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="Path traversal not allowed")

    return path


def load_knowledge_section(section: str) -> dict[str, Any]:
    path = _knowledge_path(section)
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text()) or {}


def save_knowledge_section(section: str, raw_yaml: str) -> None:
    # Validate YAML before writing
    try:
        parsed = yaml.safe_load(raw_yaml)
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid YAML: {exc}")
    if parsed is None:
        parsed = {}
    path = _knowledge_path(section)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(parsed, allow_unicode=True, sort_keys=False, default_flow_style=False))


def slugify(value: str) -> str:
    value = value.lower().strip()
    value = SLUG_RE.sub("-", value)
    value = value.strip("-")
    return value or "job"


def now_date() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def now_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_application_stage(value: str | None, fallback_status: str = "") -> str:
  stage = (value or "").strip().lower().replace(" ", "_")
  if stage in APPLICATION_STAGES:
    return stage

  if fallback_status == "submitted":
    return "applied"
  return DEFAULT_APPLICATION_STAGE


def render_application_stage_options(selected: str) -> str:
  options: list[str] = []
  for stage in APPLICATION_STAGES:
    selected_attr = " selected" if stage == selected else ""
    label = APPLICATION_STAGE_LABELS.get(stage, stage.replace("_", " ").title())
    options.append(f"<option value='{escape(stage)}'{selected_attr}>{escape(label)}</option>")
  return "".join(options)


def open_db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    if SCHEMA_PATH.exists():
        conn.executescript(SCHEMA_PATH.read_text())
        conn.commit()
    return conn


def latest_status_entry(data: dict[str, Any]) -> dict[str, Any]:
    history = data.get("status_history") or []
    if history and isinstance(history[-1], dict):
        return history[-1]
    return {}


def load_job_data(job_yaml: Path) -> dict[str, Any]:
    return yaml.safe_load(job_yaml.read_text()) or {}


def read_job_yaml(job_yaml: Path) -> dict[str, str]:
    data = load_job_data(job_yaml)
    latest = latest_status_entry(data)
    status = str(data.get("status") or latest.get("status") or "unknown")
    application_stage = normalize_application_stage(str(data.get("application_stage", "")), status)
    return {
        "slug": job_yaml.parent.name,
        "company": str(data.get("company", "?")),
        "position": str(data.get("position", "?")),
        "location": str(data.get("location", "")),
        "remote": str(data.get("remote", "")),
        "salary_range": str(data.get("salary_range", "")),
        "source": str(data.get("source", "")),
        "status": status,
        "search_priority": str(data.get("search_priority", "")),
        "date_posted": str(data.get("date_posted", "")),
        "date_scouted": str(data.get("date_scouted", "")),
        "apply_url": str(data.get("apply_url", data.get("url", ""))),
        "url": str(data.get("url", "")),
        "notes": str(data.get("notes", "")),
        "submitted_at": str(data.get("submitted_at", "")),
        "submitted_via": str(data.get("submitted_via", "")),
        "confirmation_number": str(data.get("confirmation_number", "")),
        "submitted_note": str(data.get("submitted_note", "")),
        "last_status_date": str(latest.get("date", "")),
        "last_status_note": str(latest.get("note", "")),
        "application_stage": application_stage,
        "application_stage_label": APPLICATION_STAGE_LABELS.get(
          application_stage, application_stage.replace("_", " ").title()
        ),
    }


def iter_job_yamls() -> list[Path]:
    if not JOBS_DIR.exists():
        return []
    return sorted(JOBS_DIR.glob("*/job.yaml"))


def job_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for job_yaml in iter_job_yamls():
        try:
            rows.append(read_job_yaml(job_yaml))
        except Exception:
            continue

    status_rank = {"submitted": 0, "built": 1, "scouted": 2, "blocked": 3, "closed": 4, "unknown": 5}
    rows.sort(key=lambda row: (status_rank.get(row["status"], 4), row["company"].lower(), row["position"].lower()))
    return rows


def application_detail_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for job_yaml in iter_job_yamls():
        try:
            data = load_job_data(job_yaml)
        except Exception:
            continue

        records = data.get("application_records") or []
        if not isinstance(records, list):
            continue

        for item in records:
            if not isinstance(item, dict):
                continue
            rows.append({
                "slug": job_yaml.parent.name,
                "company": str(data.get("company", "?")),
                "position": str(data.get("position", "?")),
                "recorded_at": str(item.get("recorded_at", "")),
                "modified_resume_file": str(item.get("modified_resume_file", "")),
                "modified_resume_notes": str(item.get("modified_resume_notes", "")),
                "form_question": str(item.get("form_question", "")),
                "answer_text": str(item.get("answer_text", "")),
                "notes": str(item.get("notes", "")),
            })

    rows.sort(key=lambda row: (row["recorded_at"], row["company"].lower()), reverse=True)
    return rows


def count_rows(rows: list[dict[str, str]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def escape(value: str) -> str:
    return html.escape(value or "")


def make_manual_slug(company: str, position: str) -> str:
    suffix = uuid.uuid4().hex[:8]
    return f"manual_{slugify(company)}_{slugify(position)}_{suffix}"


def infer_company_from_url(url: str) -> str:
  parsed = urlparse(url)
  host = (parsed.netloc or "").lower().strip()
  if not host:
    return "Unknown Company"

  if host.startswith("www."):
    host = host[4:]

  base = host.split(":", 1)[0]
  if "." in base:
    base = base.split(".")[0]

  label = base.replace("-", " ").strip()
  return label.title() if label else "Unknown Company"


def infer_position_from_url(url: str) -> str:
  parsed = urlparse(url)
  path = (parsed.path or "").strip("/")
  if not path:
    return "Unspecified Role"

  token = path.split("/")[-1]
  token = re.sub(r"[-_]+", " ", token)
  token = re.sub(r"\s+", " ", token).strip()
  if not token:
    return "Unspecified Role"

  return token[:250].title()


def build_auto_apply_prompt(job_dir: Path) -> str:
  return f"""You are the pipeline orchestrator. Fully apply to ONE job at {job_dir}.

Execution order:
1. Spawn a Job-Application-Builder agent for this job.
2. After build completes, verify {job_dir}/resume.pdf and {job_dir}/cover_letter.pdf exist.
3. Spawn a Job-Submiter agent for this same job.

Requirements:
- Do not process any other jobs.
- Update job.yaml status transitions correctly.
- If blocked, set status to blocked and include reason in status history.
- Return a concise final summary with result (submitted/blocked/failed).
"""


def launch_auto_apply_job(job_slug: str) -> str:
  job_dir = JOBS_DIR / job_slug
  if not (job_dir / "job.yaml").exists():
    raise HTTPException(status_code=404, detail="Job not found for auto-apply")

  LOGS_DIR.mkdir(parents=True, exist_ok=True)
  timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
  log_path = LOGS_DIR / f"auto_apply_{job_slug}_{timestamp}.log"
  prompt = build_auto_apply_prompt(job_dir)

  command = [
    "claude",
    "-p",
    prompt,
    "--dangerously-skip-permissions",
    "--max-turns",
    "180",
  ]

  def _runner() -> None:
    with log_path.open("a", encoding="utf-8") as log_file:
      log_file.write(f"[{now_timestamp()}] Starting auto-apply for {job_slug}\n")
      log_file.flush()
      try:
        process = subprocess.Popen(
          command,
          cwd=ROOT_DIR,
          stdout=log_file,
          stderr=subprocess.STDOUT,
          text=True,
        )
        process.wait()
        log_file.write(f"\n[{now_timestamp()}] Auto-apply exited with code {process.returncode}\n")
      except Exception as exc:
        log_file.write(f"\n[{now_timestamp()}] Auto-apply failed to start: {exc}\n")

  threading.Thread(target=_runner, daemon=True).start()
  return str(log_path.relative_to(ROOT_DIR))


def build_pipeline_prompt(stage: str, keywords: str, location: str) -> str:
    if stage == "scout":
        kw = keywords or "Software Engineer"
        loc = location or "Seattle, WA"
        return (
            f"You are the pipeline orchestrator. Run Stage 1 (Scouting) only.\n"
            f"Spawn a Job-Scouter agent to search for '{kw}' jobs in '{loc}'.\n"
            "Check data/jobs/scout-state.yaml to resume from where the last scout left off.\n"
            "Report how many new jobs were saved when done."
        )
    elif stage == "build":
        return (
            "You are the pipeline orchestrator. Run Stage 3 (Build) only.\n"
            "Find all jobs with status: scouted in data/jobs/.\n"
            "For each scouted job, spawn a Job-Application-Builder agent.\n"
            "Multiple builds can run in parallel.\n"
            "Report how many succeeded and failed when done."
        )
    elif stage == "submit":
        return (
            "You are the pipeline orchestrator. Run Stage 5 (Submit) only.\n"
            "Find all jobs with status: built in data/jobs/.\n"
            "For each built job, spawn a Job-Submiter agent.\n"
            "Report results when done."
        )
    else:
        raise ValueError(f"Unknown pipeline stage: {stage}")


def launch_pipeline_stage(stage: str, keywords: str = "", location: str = "") -> str:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = LOGS_DIR / f"pipeline_{stage}_{timestamp}.log"
    prompt = build_pipeline_prompt(stage, keywords, location)

    command = [
        "claude",
        "-p",
        prompt,
        "--dangerously-skip-permissions",
        "--max-turns",
        "180",
    ]

    def _runner() -> None:
        with log_path.open("a", encoding="utf-8") as log_file:
            log_file.write(f"[{now_timestamp()}] Starting pipeline stage: {stage}\n")
            log_file.flush()
            try:
                process = subprocess.Popen(
                    command,
                    cwd=ROOT_DIR,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                process.wait()
                log_file.write(f"\n[{now_timestamp()}] Pipeline stage '{stage}' exited with code {process.returncode}\n")
            except Exception as exc:
                log_file.write(f"\n[{now_timestamp()}] Pipeline stage '{stage}' failed to start: {exc}\n")

    threading.Thread(target=_runner, daemon=True).start()
    return str(log_path.relative_to(ROOT_DIR))


def _job_exists_by_url(url: str) -> bool:
    if not url:
        return False

    for row in job_rows():
        if row.get("url") == url:
            return True

    conn = open_db()
    try:
        row = conn.execute("SELECT 1 FROM jobs WHERE url = ? LIMIT 1", (url,)).fetchone()
        return row is not None
    finally:
        conn.close()


def _upsert_job_in_db(job_data: dict[str, Any]) -> None:
    conn = open_db()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO jobs
              (slug, url, apply_url, company, position, location, remote,
               salary_range, date_posted, date_scouted, source, search_priority, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_data["slug"],
                job_data["url"],
                job_data.get("apply_url"),
                job_data["company"],
                job_data["position"],
                job_data.get("location"),
                job_data.get("remote"),
                job_data.get("salary_range"),
                job_data.get("date_posted"),
                job_data.get("date_scouted"),
                job_data.get("source"),
                job_data.get("search_priority"),
                job_data.get("status", "scouted"),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _update_job_in_db(slug: str, job_data: dict[str, Any]) -> None:
    """Update the DB row for `slug`, or insert one if it doesn't exist yet.

    _find_job_yaml() (every caller's first step) locates jobs purely from
    disk, independent of whether a DB row exists for that slug — e.g. a job
    that was scouted without its insert step ever running (a known gap
    elsewhere in this pipeline) or a manually-added job.yaml. A bare UPDATE
    would silently affect 0 rows in that case with no error and no visible
    sign anything went wrong, leaving the DB permanently out of sync with a
    job the user just explicitly acted on through this UI.
    """
    conn = open_db()
    try:
        # COALESCE guards url/company/position (all NOT NULL) against a
        # job_data dict that's missing one of them — keep the existing DB
        # value instead of crashing the whole request with an
        # IntegrityError over a field this particular caller didn't touch.
        cur = conn.execute(
            """
            UPDATE jobs
               SET url = COALESCE(?, url), apply_url = ?, company = COALESCE(?, company),
                   position = COALESCE(?, position), location = ?, remote = ?,
                   salary_range = ?, date_posted = ?, date_scouted = ?, source = ?,
                   search_priority = ?, status = ?, updated_at = datetime('now')
             WHERE slug = ?
            """,
            (
                job_data.get("url"),
                job_data.get("apply_url"),
                job_data.get("company"),
                job_data.get("position"),
                job_data.get("location"),
                job_data.get("remote"),
                job_data.get("salary_range"),
                job_data.get("date_posted"),
                job_data.get("date_scouted"),
                job_data.get("source"),
                job_data.get("search_priority"),
                job_data.get("status", "scouted"),
                slug,
            ),
        )
        if cur.rowcount == 0:
            conn.execute(
                """
                INSERT OR IGNORE INTO jobs
                  (slug, url, apply_url, company, position, location, remote,
                   salary_range, date_posted, date_scouted, source, search_priority, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    slug,
                    job_data.get("url"),
                    job_data.get("apply_url"),
                    job_data.get("company", ""),
                    job_data.get("position", ""),
                    job_data.get("location"),
                    job_data.get("remote"),
                    job_data.get("salary_range"),
                    job_data.get("date_posted"),
                    job_data.get("date_scouted"),
                    job_data.get("source"),
                    job_data.get("search_priority"),
                    job_data.get("status", "scouted"),
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _normalize_date(value: str | None) -> str:
    text = (value or "").strip()
    if text:
        return text
    return now_date()


def _find_job_yaml(job_ref: str) -> Path:
    ref = job_ref.strip()
    if not ref:
        raise HTTPException(status_code=400, detail="job_ref is required")

    candidate = JOBS_DIR / ref / "job.yaml"
    if candidate.exists():
        return candidate

    for job_yaml in iter_job_yamls():
        try:
            data = load_job_data(job_yaml)
        except Exception:
            continue
        if job_yaml.parent.name == ref:
            return job_yaml
        if ref in {str(data.get("url", "")), str(data.get("apply_url", ""))}:
            return job_yaml

    raise HTTPException(status_code=404, detail="Could not find a job matching that slug or URL")


def create_manual_job(payload: JobCreate) -> dict[str, str]:
    company = payload.company.strip()
    position = payload.position.strip()
    if not company or not position:
        raise HTTPException(status_code=400, detail="company and position are required")

    slug = make_manual_slug(company, position)
    url = (payload.url or "").strip() or f"manual://{slug}"
    if _job_exists_by_url(url):
        raise HTTPException(status_code=409, detail="That job URL already exists in the tracker")

    today = now_date()
    job_dir = JOBS_DIR / slug
    job_dir.mkdir(parents=True, exist_ok=False)

    job_data: dict[str, Any] = {
        "slug": slug,
        "company": company,
        "position": position,
        "url": url,
        "apply_url": url,
        "location": (payload.location or "").strip(),
        "remote": (payload.remote or "").strip(),
        "search_priority": 1,
        "salary_range": (payload.salary_range or "").strip(),
        "date_posted": today,
        "date_scouted": today,
        "source": (payload.source or "manual").strip() or "manual",
        "description": (payload.notes or "").strip(),
        "notes": (payload.notes or "").strip(),
        "status": "scouted",
        "application_stage": DEFAULT_APPLICATION_STAGE,
        "status_history": [
            {
                "date": today,
                "status": "scouted",
                "note": "Manually added from the FastAPI tracker",
            }
        ],
    }

    job_yaml = job_dir / "job.yaml"
    job_yaml.write_text(yaml.safe_dump(job_data, sort_keys=False, allow_unicode=True, default_flow_style=False))
    _upsert_job_in_db(job_data)
    return read_job_yaml(job_yaml)


def create_or_find_job_for_url(payload: AutoApplyLinkRequest) -> dict[str, str]:
    raw_url = (payload.url or "").strip()
    if not raw_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Provide a valid http(s) job URL")

    for row in job_rows():
        if raw_url in {row.get("url", ""), row.get("apply_url", "")}:
            return row

    company = (payload.company or "").strip() or infer_company_from_url(raw_url)
    position = (payload.position or "").strip() or infer_position_from_url(raw_url)
    created = create_manual_job(
        JobCreate(
            company=company,
            position=position,
            url=raw_url,
            source="manual-link",
            notes="Auto-created from tracker link drop",
        )
    )
    return created


def queue_auto_apply_from_link(payload: AutoApplyLinkRequest) -> dict[str, str]:
    row = create_or_find_job_for_url(payload)
    log_path = launch_auto_apply_job(row["slug"])
    return {
        "slug": row["slug"],
        "company": row["company"],
        "position": row["position"],
        "url": row["apply_url"],
        "status": "queued",
        "log_path": log_path,
    }


def _generate_with_ollama(prompt: str, timeout_seconds: int = 120) -> str:
    model = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
    }
    payload_bytes = json.dumps(payload).encode("utf-8")

    # Primary endpoint from .env, plus a fallback via the box's default
    # gateway (mirrors local_model.py's _default_gateway_host) — covers
    # WSL2/Windows-host and VM-under-hypervisor setups where the configured
    # OLLAMA_API_URL can go stale after a reboot or a VM network mode change.
    primary = os.getenv("OLLAMA_API_URL", "http://localhost:11434/api/generate")
    candidates = [primary]
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from local_model import _default_gateway_host
        gw = _default_gateway_host()
        if gw:
            fallback = f"{gw}/api/generate"
            if fallback != primary:
                candidates.append(fallback)
    except Exception:
        pass

    body = None
    last_exc: Exception | None = None
    used_endpoint = primary
    for endpoint in candidates:
        request = Request(
            endpoint,
            data=payload_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                body = response.read().decode("utf-8")
            used_endpoint = endpoint
            last_exc = None
            break
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else str(exc)
            raise HTTPException(status_code=502, detail=f"Ollama API error: {detail}") from exc
        except URLError as exc:
            last_exc = exc
            continue

    if last_exc is None and used_endpoint != primary:
        print(
            f"[job_tracker] Note: {primary} was unreachable; used {used_endpoint} instead. "
            f"Consider updating OLLAMA_API_URL in .env.",
            file=sys.stderr,
        )

    if last_exc is not None or body is None:
        raise HTTPException(
            status_code=503,
            detail=f"Could not reach Ollama at {primary}"
            + (f" (also tried {candidates[1]})" if len(candidates) > 1 else "")
            + ". Make sure it is running and OLLAMA_API_URL in .env is correct.",
        ) from last_exc

    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail="Invalid JSON response from Ollama") from exc

    answer = str(data.get("response") or "").strip()
    if not answer:
        raise HTTPException(status_code=502, detail="Ollama returned an empty response")
    return answer


def _generate_with_claude(prompt: str, timeout_seconds: int = 120) -> str:
    try:
        result = subprocess.run(
            [
                "claude",
                "-p",
                prompt,
                "--dangerously-skip-permissions",
                "--max-turns",
                "80",
            ],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="Claude CLI not found on this machine") from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="AI answer timed out; try a shorter prompt") from exc

    answer = (result.stdout or "").strip()
    if result.returncode != 0 or not answer:
        stderr = (result.stderr or "").strip()
        detail = stderr or "AI assistant failed to generate an answer"
        raise HTTPException(status_code=502, detail=detail)
    return answer


def generate_manual_assist_answer(payload: ManualAssistRequest) -> dict[str, str]:
    question = payload.question.strip()
    context = (payload.context or "").strip()
    job_ref = (payload.job_ref or "").strip()

    if not question:
        raise HTTPException(status_code=400, detail="Question is required")

    job_summary = ""
    if job_ref:
        try:
            job_yaml = _find_job_yaml(job_ref)
            row = read_job_yaml(job_yaml)
            job_summary = (
                f"Company: {row.get('company', '')}\n"
                f"Position: {row.get('position', '')}\n"
                f"Location: {row.get('location', '')}\n"
                f"Source URL: {row.get('apply_url', '')}\n"
            )
        except HTTPException:
            # Keep going; job_ref is optional for this workflow.
            pass

    prompt = (
        "You are helping fill a job application form manually. "
        "Write one concise, professional answer in first person. "
        "Return plain text only (no markdown).\n\n"
        f"Job Context:\n{job_summary or 'Not provided'}\n"
        f"Additional Context:\n{context or 'None'}\n\n"
        f"Question:\n{question}\n\n"
        "Answer:"
    )

    provider = os.getenv("MANUAL_ASSIST_PROVIDER", "ollama").strip().lower()
    if provider == "ollama":
        answer = _generate_with_ollama(prompt)
    elif provider == "claude":
        answer = _generate_with_claude(prompt)
    else:
        raise HTTPException(
            status_code=400,
            detail="Unsupported MANUAL_ASSIST_PROVIDER. Use 'ollama' or 'claude'.",
        )

    return {
        "answer": answer,
        "job_ref": job_ref,
    }


def record_submission(payload: SubmissionRecord) -> dict[str, str]:
    job_yaml = _find_job_yaml(payload.job_ref)
    data = load_job_data(job_yaml)

    submitted_at = _normalize_date(payload.submitted_at)
    submitted_via = (payload.submitted_via or "").strip()
    confirmation_number = (payload.confirmation_number or "").strip()
    notes = (payload.notes or "").strip()

    data["status"] = "submitted"
    data["submitted_at"] = submitted_at
    data["submitted_via"] = submitted_via
    data["confirmation_number"] = confirmation_number
    data["submitted_note"] = notes

    data.setdefault("submitted", {})
    if isinstance(data["submitted"], dict):
        data["submitted"]["at"] = submitted_at
        data["submitted"]["via"] = submitted_via
        data["submitted"]["confirmation_number"] = confirmation_number
        data["submitted"]["notes"] = notes

    history = data.get("status_history") or []
    history.append(
        {
            "date": submitted_at,
            "status": "submitted",
            "note": notes or f"Submitted via {submitted_via or 'manual tracker'}",
        }
    )
    data["status_history"] = history

    job_yaml.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False))
    _update_job_in_db(job_yaml.parent.name, data)
    return read_job_yaml(job_yaml)


def record_application_detail(payload: ApplicationDetailRecord) -> dict[str, str]:
    job_yaml = _find_job_yaml(payload.job_ref)
    data = load_job_data(job_yaml)

    records = data.get("application_records") or []
    if not isinstance(records, list):
        records = []

    records.append(
        {
            "recorded_at": now_timestamp(),
            "modified_resume_file": (payload.modified_resume_file or "").strip(),
            "modified_resume_notes": (payload.modified_resume_notes or "").strip(),
            "form_question": payload.form_question.strip(),
            "answer_text": payload.answer_text.strip(),
            "notes": (payload.notes or "").strip(),
        }
    )

    data["application_records"] = records
    job_yaml.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False))
    return read_job_yaml(job_yaml)


def record_application_stage(payload: ApplicationStageRecord) -> dict[str, str]:
    job_yaml = _find_job_yaml(payload.job_ref)
    data = load_job_data(job_yaml)

    stage = normalize_application_stage(payload.application_stage)
    data["application_stage"] = stage

    history = data.get("application_stage_history") or []
    if not isinstance(history, list):
        history = []
    history.append(
        {
            "date": now_timestamp(),
            "stage": stage,
            "label": APPLICATION_STAGE_LABELS.get(stage, stage.replace("_", " ").title()),
        }
    )
    data["application_stage_history"] = history

    job_yaml.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False))
    _update_job_in_db(job_yaml.parent.name, data)
    return read_job_yaml(job_yaml)


def render_dashboard(rows: list[dict[str, str]]) -> str:
    counts = count_rows(rows)
    total = len(rows)
    generated = now_timestamp()
    has_rows = len(rows) > 0

    cards = [
        ("total", total),
        ("scouted", counts.get("scouted", 0)),
        ("built", counts.get("built", 0)),
        ("submitted", counts.get("submitted", 0)),
        ("blocked", counts.get("blocked", 0)),
        ("closed", counts.get("closed", 0)),
    ]

    card_html = "".join(
        f"<div class='card'><span>{escape(label)}</span><strong>{value}</strong></div>"
        for label, value in cards
    )

    table_rows = []
    for row in rows:
        status_class = row["status"] if row["status"] in {"submitted", "built", "scouted", "blocked", "closed"} else "other"
        apply_url = row["apply_url"]
        url_cell = f"<a href='{escape(apply_url)}' target='_blank' rel='noreferrer'>open</a>" if apply_url else ""
        notes = row["notes"] or row["last_status_note"]
        sort_date = row["submitted_at"] or row["date_posted"] or row["date_scouted"] or row["last_status_date"]
        submitted = row["submitted_at"]
        if row["submitted_via"] or row["confirmation_number"]:
            submitted = " / ".join(
                part for part in [row["submitted_at"], row["submitted_via"], row["confirmation_number"]] if part
            )

        stage_options = render_application_stage_options(row["application_stage"])
        table_rows.append(
          f"<tr class='job-row' data-company='{escape(row['company'])}' data-position='{escape(row['position'])}' data-sort-date='{escape(sort_date)}'>"
            f"<td>{escape(row['company'])}</td>"
            f"<td>{escape(row['position'])}</td>"
            f"<td><span class='badge {status_class}'>{escape(row['status'])}</span></td>"
            f"<td><select class='stage-select' data-job-ref='{escape(row['slug'])}' data-current='{escape(row['application_stage'])}'>{stage_options}</select><div class='stage-save' aria-live='polite'></div></td>"
            f"<td>{escape(row['location'])}</td>"
            f"<td>{escape(row['remote'])}</td>"
            f"<td>{escape(row['salary_range'])}</td>"
            f"<td>{escape(row['source'])}</td>"
            f"<td>{escape(row['search_priority'])}</td>"
            f"<td>{escape(row['date_posted'])}</td>"
            f"<td>{escape(row['date_scouted'])}</td>"
            f"<td>{escape(submitted)}</td>"
            f"<td>{escape(notes)}</td>"
            f"<td>{url_cell}</td>"
            "</tr>"
        )

    if not has_rows:
        table_rows.append("<tr id='jobs-empty-row'><td colspan='14'>No job records available yet.</td></tr>")
    else:
        table_rows.append("<tr id='jobs-empty-row' style='display:none'><td colspan='14'>No matching companies.</td></tr>")

    return f"""<!doctype html>
<html lang='en'>
<head>
  <meta charset='utf-8'>
  <meta name='viewport' content='width=device-width, initial-scale=1'>
  <title>Mercury Job Tracker</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f4f1ea;
      --panel: rgba(255, 255, 255, 0.88);
      --ink: #1f2937;
      --muted: #667085;
      --line: #d6d3cc;
      --accent: #0f766e;
      --submitted: #166534;
      --built: #1d4ed8;
      --scouted: #92400e;
      --blocked: #b91c1c;
      --closed: #475569;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      color: var(--ink);
      background:
        radial-gradient(circle at top left, rgba(15, 118, 110, 0.14), transparent 30%),
        radial-gradient(circle at top right, rgba(29, 78, 216, 0.10), transparent 25%),
        var(--bg);
    }}
    .wrap {{ max-width: 1500px; margin: 0 auto; padding: 28px; }}
    h1 {{ margin: 0 0 8px; font-size: 34px; letter-spacing: -0.03em; }}
    .sub {{ color: var(--muted); margin-bottom: 18px; }}
    .topline {{ display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; color: var(--muted); font-size: 14px; margin-bottom: 16px; }}
    .topline a {{ color: var(--accent); text-decoration: none; font-weight: 700; }}
    .topline a:hover {{ text-decoration: underline; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 12px; margin-bottom: 18px; }}
    .card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px; box-shadow: 0 10px 30px rgba(15, 23, 42, 0.05); }}
    .card span {{ display: block; color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: 0.08em; }}
    .card strong {{ display: block; margin-top: 6px; font-size: 22px; }}
    .panel {{ background: var(--panel); border: 1px solid var(--line); border-radius: 18px; overflow: hidden; box-shadow: 0 20px 50px rgba(15, 23, 42, 0.08); margin-bottom: 18px; }}
    .panel-header {{ padding: 16px 18px; border-bottom: 1px solid var(--line); display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; }}
    .panel-header h2 {{ margin: 0; font-size: 18px; }}
    .panel-header p {{ margin: 0; color: var(--muted); font-size: 14px; }}
    .records-tools {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      align-items: center;
      width: 100%;
      margin-top: 10px;
    }}
    .records-search {{
      width: min(420px, 100%);
      border: 1px solid #d8d5cf;
      border-radius: 12px;
      padding: 10px 12px;
      font: inherit;
      background: #fff;
    }}
    .records-actions {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
    .records-sort {{
      border: 1px solid #d8d5cf;
      border-radius: 999px;
      padding: 9px 14px;
      background: #fff;
      color: var(--ink);
      font: inherit;
      font-weight: 600;
      cursor: pointer;
      box-shadow: none;
    }}
    .records-sort:hover {{ background: #f7f8fa; filter: none; }}
    .records-meta {{ color: var(--muted); font-size: 13px; }}
    .stage-select {{
      width: 100%;
      border: 1px solid #d8d5cf;
      border-radius: 10px;
      padding: 7px 10px;
      font: inherit;
      background: #fff;
      color: var(--ink);
    }}
    .stage-save {{
      min-height: 16px;
      margin-top: 4px;
      font-size: 12px;
      color: var(--muted);
    }}
    .form-grid {{ display: grid; grid-template-columns: repeat(12, 1fr); gap: 12px; padding: 18px; }}
    .field {{ grid-column: span 4; display: flex; flex-direction: column; gap: 6px; }}
    .field.wide {{ grid-column: span 6; }}
    .field.full {{ grid-column: 1 / -1; }}
    label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; }}
    input, textarea {{
      width: 100%;
      border: 1px solid #d8d5cf;
      background: #fff;
      color: var(--ink);
      border-radius: 12px;
      padding: 11px 12px;
      font: inherit;
      outline: none;
    }}
    input:focus, textarea:focus {{ border-color: var(--accent); box-shadow: 0 0 0 3px rgba(15, 118, 110, 0.14); }}
    textarea {{ min-height: 92px; resize: vertical; }}
    .actions {{ grid-column: 1 / -1; display: flex; justify-content: flex-end; gap: 10px; }}
    button {{
      border: 0;
      border-radius: 999px;
      padding: 12px 18px;
      background: linear-gradient(135deg, #0f766e, #115e59);
      color: white;
      font-weight: 700;
      cursor: pointer;
      box-shadow: 0 12px 24px rgba(15, 118, 110, 0.22);
    }}
    button:hover {{ filter: brightness(1.05); }}
    .table-wrap {{ overflow-x: auto; overflow-y: visible; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 1600px; }}
    thead th {{ position: sticky; top: 0; z-index: 1; background: #f8fafc; border-bottom: 1px solid var(--line); text-align: left; padding: 12px 14px; font-size: 12px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
    tbody td {{ border-bottom: 1px solid #ece8df; padding: 12px 14px; vertical-align: top; }}
    tbody tr:nth-child(even) {{ background: #fcfbf7; }}
    tbody tr:hover {{ background: #f5faf9; }}
    .badge {{ display: inline-flex; align-items: center; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; }}
    .badge.submitted {{ background: rgba(22, 101, 52, 0.12); color: var(--submitted); }}
    .badge.built {{ background: rgba(29, 78, 216, 0.12); color: var(--built); }}
    .badge.scouted {{ background: rgba(146, 64, 14, 0.12); color: var(--scouted); }}
    .badge.blocked {{ background: rgba(185, 28, 28, 0.12); color: var(--blocked); }}
    .badge.closed {{ background: rgba(71, 85, 105, 0.12); color: var(--closed); }}
    .badge.other {{ background: rgba(100, 116, 139, 0.12); color: #475569; }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .note {{ color: var(--muted); font-size: 13px; padding: 0 18px 16px; }}
    .status {{ padding: 0 18px 18px; color: var(--muted); font-size: 14px; }}
    @media (max-width: 960px) {{
      .field, .field.wide {{ grid-column: 1 / -1; }}
    }}
  </style>
</head>
<body>
  <div class='wrap'>
    <h1>Mercury Job Tracker</h1>
    <div class='sub'>FastAPI spreadsheet view for tracked job positions. Use Job Actions for creating records and marking submissions.</div>
    <div class='topline'>
      <div>Generated {escape(generated)} • Rows: {total}</div>
      <div><a href='/job-actions'>Job Actions</a> • <a href='/application-notes'>Application Notes</a> • <a href='/manual-assist'>Manual Assist</a> • <a href='/profile'>Profile</a></div>
    </div>
    <div class='cards'>{card_html}</div>

    <section class='panel'>
      <div class='panel-header'>
        <div>
          <h2>Workflow Actions</h2>
          <p>Creation and submission forms are on a separate page so this view stays focused on the spreadsheet.</p>
        </div>
        <a href='/job-actions'>Open Job Actions</a>
      </div>
      <div class='note'>Open Job Actions to create job records, mark jobs as submitted, and queue auto-apply from a URL.</div>
    </section>

    <section class='panel'>
      <div class='panel-header'>
        <div>
          <h2>Spreadsheet view</h2>
          <p>Sort order is submitted, built, scouted, then blocked so the active work stays near the top.</p>
          <div class='records-tools'>
            <input id='company-search' class='records-search' type='search' placeholder='Search by company or position'>
            <div id='company-search-count' class='records-meta'></div>
          </div>
        </div>
        <div class='records-actions'>
          <button type='button' id='date-sort-btn' class='records-sort'>Latest to Oldest</button>
          <a href='/api/jobs.csv'>Download CSV</a>
        </div>
      </div>
      <div class='table-wrap'>
        <table>
          <thead>
            <tr>
              <th>Company</th>
              <th>Position</th>
              <th>Status</th>
              <th>Application Stage</th>
              <th>Location</th>
              <th>Remote</th>
              <th>Salary</th>
              <th>Source</th>
              <th>Priority</th>
              <th>Posted</th>
              <th>Scouted</th>
              <th>Submitted</th>
              <th>Notes</th>
              <th>URL</th>
            </tr>
          </thead>
          <tbody>
            {''.join(table_rows)}
          </tbody>
        </table>
      </div>
    </section>
  </div>

  <script>
    const companySearch = document.getElementById('company-search');
    const companySearchCount = document.getElementById('company-search-count');
    const dateSortButton = document.getElementById('date-sort-btn');
    const jobRows = Array.from(document.querySelectorAll('tr.job-row'));
    const jobsEmptyRow = document.getElementById('jobs-empty-row');
    const jobsTbody = document.querySelector('.table-wrap tbody');
    const stageSelects = Array.from(document.querySelectorAll('.stage-select'));
    let dateSortDirection = 'desc';

    const applyCompanyFilter = () => {{
      const query = (companySearch?.value || '').trim().toLowerCase();
      let visible = 0;

      jobRows.forEach((row) => {{
        const company = (row.getAttribute('data-company') || '').toLowerCase();
        const position = (row.getAttribute('data-position') || '').toLowerCase();
        const matches = !query || company.includes(query) || position.includes(query);
        row.style.display = matches ? '' : 'none';
        if (matches) visible += 1;
      }});

      if (companySearchCount) {{
        companySearchCount.textContent = `${{visible}} result${{visible === 1 ? '' : 's'}}`;
      }}

      if (jobsEmptyRow) {{
        if (jobRows.length === 0) {{
          jobsEmptyRow.style.display = '';
        }} else {{
          jobsEmptyRow.style.display = visible === 0 ? '' : 'none';
        }}
      }}
    }};

    const toSortableTimestamp = (rawValue) => {{
      const value = (rawValue || '').trim();
      if (!value) return Number.NEGATIVE_INFINITY;

      const primary = value.split(' / ')[0].trim();
      const parsed = Date.parse(primary);
      if (!Number.isNaN(parsed)) return parsed;
      return Number.NEGATIVE_INFINITY;
    }};

    const applyDateSort = () => {{
      if (!jobsTbody) return;

      const sortedRows = [...jobRows].sort((a, b) => {{
        const aTs = toSortableTimestamp(a.getAttribute('data-sort-date'));
        const bTs = toSortableTimestamp(b.getAttribute('data-sort-date'));

        if (aTs !== bTs) {{
          return dateSortDirection === 'desc' ? bTs - aTs : aTs - bTs;
        }}

        const aCompany = (a.getAttribute('data-company') || '').toLowerCase();
        const bCompany = (b.getAttribute('data-company') || '').toLowerCase();
        return aCompany.localeCompare(bCompany);
      }});

      sortedRows.forEach((row) => jobsTbody.appendChild(row));
      if (jobsEmptyRow) jobsTbody.appendChild(jobsEmptyRow);

      if (dateSortButton) {{
        dateSortButton.textContent = dateSortDirection === 'desc' ? 'Latest to Oldest' : 'Oldest to Latest';
      }}

      applyCompanyFilter();
    }};

    stageSelects.forEach((selectEl) => {{
      selectEl.addEventListener('change', async () => {{
        const jobRef = selectEl.getAttribute('data-job-ref');
        const previous = selectEl.getAttribute('data-current') || '';
        const next = selectEl.value;
        const feedback = selectEl.parentElement?.querySelector('.stage-save');
        if (!jobRef || next === previous) return;

        if (feedback) feedback.textContent = 'Saving...';
        selectEl.disabled = true;

        try {{
          const response = await fetch('/api/application-stage', {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify({{ job_ref: jobRef, application_stage: next }}),
          }});
          const body = await response.json();
          if (!response.ok) {{
            throw new Error(body.detail || 'Unable to save application stage');
          }}

          selectEl.setAttribute('data-current', body.application_stage);
          if (feedback) feedback.textContent = 'Saved';
        }} catch (error) {{
          selectEl.value = previous;
          if (feedback) feedback.textContent = `Error: ${{error.message}}`;
        }} finally {{
          selectEl.disabled = false;
          if (feedback && !feedback.textContent.startsWith('Error:')) {{
            setTimeout(() => {{ feedback.textContent = ''; }}, 1200);
          }}
        }}
      }});
    }});

    dateSortButton?.addEventListener('click', () => {{
      dateSortDirection = dateSortDirection === 'desc' ? 'asc' : 'desc';
      applyDateSort();
    }});

    companySearch?.addEventListener('input', applyCompanyFilter);
    applyDateSort();
  </script>
</body>
</html>"""


def render_application_notes_page(rows: list[dict[str, str]], records: list[dict[str, str]]) -> str:
    generated = now_timestamp()

    options = "".join(
        f"<option value='{escape(row['slug'])}'>{escape(row['company'])} — {escape(row['position'])}</option>"
        for row in rows
    )

    record_rows = []
    has_records = len(records) > 0
    for idx, item in enumerate(records):
      detail_id = f"detail-{idx}"
      record_rows.append(
        f"<tr class='summary-row' data-detail-target='{detail_id}'>"
        f"<td>{escape(item['recorded_at'])}</td>"
        f"<td>{escape(item['company'])}</td>"
        f"<td>{escape(item['position'])}</td>"
        f"<td>{escape(item['slug'])}</td>"
        f"<td><button type='button' class='details-toggle' data-target='{detail_id}'>View details</button></td>"
        "</tr>"
        f"<tr id='{detail_id}' class='details-row'>"
        "<td colspan='5'>"
        "<div class='details-grid'>"
        f"<div><strong>Modified Resume File</strong><p>{escape(item['modified_resume_file']) or 'n/a'}</p></div>"
        f"<div><strong>Modified Resume Notes</strong><p>{escape(item['modified_resume_notes']) or 'n/a'}</p></div>"
        f"<div><strong>Form Question</strong><p>{escape(item['form_question'])}</p></div>"
        f"<div><strong>Answer</strong><p>{escape(item['answer_text'])}</p></div>"
        f"<div><strong>Extra Notes</strong><p>{escape(item['notes']) or 'n/a'}</p></div>"
        "</div>"
        "</td>"
        "</tr>"
      )

    if not has_records:
      record_rows.append("<tr id='empty-records-row'><td colspan='5'>No application details recorded yet.</td></tr>")
    else:
      record_rows.append("<tr id='empty-records-row' style='display:none'><td colspan='5'>No matching records.</td></tr>")

    return f"""<!doctype html>
<html lang='en'>
<head>
  <meta charset='utf-8'>
  <meta name='viewport' content='width=device-width, initial-scale=1'>
  <title>Application Notes</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #eef3f1;
      --panel: #ffffff;
      --ink: #1f2937;
      --muted: #667085;
      --line: #d7dde1;
      --accent: #0f766e;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      color: var(--ink);
      background:
        radial-gradient(circle at top right, rgba(15, 118, 110, 0.08), transparent 30%),
        var(--bg);
    }}
    .wrap {{ max-width: 1600px; margin: 0 auto; padding: 28px; }}
    h1 {{ margin: 0 0 6px; font-size: 34px; letter-spacing: -0.03em; }}
    .sub {{ color: var(--muted); margin-bottom: 16px; }}
    .meta {{ display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; color: var(--muted); font-size: 14px; margin-bottom: 16px; }}
    .meta a {{ color: var(--accent); text-decoration: none; font-weight: 700; }}
    .meta a:hover {{ text-decoration: underline; }}
    .panel {{ background: var(--panel); border: 1px solid var(--line); border-radius: 16px; overflow: hidden; margin-bottom: 16px; box-shadow: 0 12px 28px rgba(15, 23, 42, 0.06); }}
    .panel-header {{ padding: 16px 18px; border-bottom: 1px solid var(--line); }}
    .panel-header h2 {{ margin: 0; font-size: 20px; }}
    .panel-header p {{ margin: 6px 0 0; color: var(--muted); }}
    .form-grid {{ display: grid; grid-template-columns: repeat(12, 1fr); gap: 12px; padding: 18px; }}
    .field {{ grid-column: span 4; display: flex; flex-direction: column; gap: 6px; }}
    .field.wide {{ grid-column: span 6; }}
    .field.full {{ grid-column: 1 / -1; }}
    label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; }}
    input, textarea {{ width: 100%; border: 1px solid #d8dfe4; border-radius: 12px; padding: 11px 12px; font: inherit; }}
    textarea {{ min-height: 110px; resize: vertical; }}
    .actions {{ grid-column: 1 / -1; display: flex; justify-content: flex-end; }}
    button {{ border: 0; border-radius: 999px; padding: 12px 18px; background: linear-gradient(135deg, #0f766e, #115e59); color: #fff; font-weight: 700; cursor: pointer; }}
    .status {{ padding: 0 18px 18px; color: var(--muted); }}
    .table-wrap {{ overflow: auto; max-height: calc(100vh - 320px); }}
    table {{ width: 100%; border-collapse: collapse; min-width: 920px; }}
    thead th {{ position: sticky; top: 0; background: #f8fafc; border-bottom: 1px solid var(--line); text-align: left; padding: 12px 14px; font-size: 12px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
    tbody td {{ border-bottom: 1px solid #edf1f4; padding: 12px 14px; vertical-align: top; }}
    tbody tr:nth-child(even) {{ background: #fbfcfd; }}
    .details-toggle {{
      border: 1px solid #d7dde1;
      background: #fff;
      color: var(--accent);
      border-radius: 999px;
      padding: 6px 12px;
      font-weight: 700;
      cursor: pointer;
    }}
    .details-toggle:hover {{ background: #f1f7f6; }}
    .details-row {{ display: none; background: #f7fbfa !important; }}
    .details-row.open {{ display: table-row; }}
    .details-grid {{ display: grid; grid-template-columns: 1fr; gap: 10px; }}
    .details-grid strong {{ display: block; font-size: 12px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); margin-bottom: 4px; }}
    .details-grid p {{ margin: 0; white-space: pre-wrap; word-break: break-word; }}
    .records-tools {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      align-items: center;
      margin-top: 10px;
    }}
    .records-search {{
      width: min(460px, 100%);
      border: 1px solid #d8dfe4;
      border-radius: 12px;
      padding: 10px 12px;
      font: inherit;
    }}
    .records-meta {{ color: var(--muted); font-size: 13px; }}
    @media (max-width: 960px) {{
      .field, .field.wide {{ grid-column: 1 / -1; }}
    }}
  </style>
</head>
<body>
  <div class='wrap'>
    <h1>Application Notes</h1>
    <div class='sub'>Store modified resume details and every application form question with the exact answer submitted.</div>
    <div class='meta'><div>Generated {escape(generated)} • Jobs: {len(rows)} • Records: {len(records)}</div><div><a href='/'>Job Tracker</a> • <a href='/job-actions'>Job Actions</a> • <a href='/manual-assist'>Manual Assist</a> • <a href='/profile'>Profile</a></div></div>

    <section class='panel'>
      <div class='panel-header'>
        <h2>Record Resume and Question/Answer</h2>
        <p>Use the job slug (or paste a known URL), then record one question and one answer at a time. Submit again for each additional question.</p>
      </div>
      <form id='detail-form' class='form-grid'>
        <div class='field wide'>
          <label for='job_ref'>Job slug or URL</label>
          <input id='job_ref' name='job_ref' list='job-options' placeholder='amazon_software-engineer---backend_9e7e5e8c' required>
          <datalist id='job-options'>{options}</datalist>
        </div>
        <div class='field wide'>
          <label for='modified_resume_file'>Modified resume file/path</label>
          <input id='modified_resume_file' name='modified_resume_file' placeholder='data/jobs/<slug>/resume.pdf or custom file path'>
        </div>
        <div class='field full'>
          <label for='modified_resume_notes'>Modified resume notes</label>
          <textarea id='modified_resume_notes' name='modified_resume_notes' placeholder='What was changed in this resume for this specific role?'></textarea>
        </div>
        <div class='field full'>
          <label for='form_question'>Form question</label>
          <textarea id='form_question' name='form_question' placeholder='Paste the exact application question' required></textarea>
        </div>
        <div class='field full'>
          <label for='answer_text'>What you wrote</label>
          <textarea id='answer_text' name='answer_text' placeholder='Paste the exact submitted answer' required></textarea>
        </div>
        <div class='field full'>
          <label for='notes'>Extra notes</label>
          <textarea id='notes' name='notes' placeholder='Any constraints, edits, rationale, or follow-up notes.'></textarea>
        </div>
        <div class='actions'>
          <button type='submit'>Save Application Detail</button>
        </div>
      </form>
      <div id='detail-status' class='status'></div>
    </section>

    <section class='panel'>
      <div class='panel-header'>
        <h2>Recorded Details</h2>
        <p>Newest entries first. Each row is one question/answer record tied to a specific job.</p>
        <div class='records-tools'>
          <input id='records-search' class='records-search' type='search' placeholder='Search company, position, slug, question, answer, or notes'>
          <div id='records-search-count' class='records-meta'></div>
        </div>
      </div>
      <div class='table-wrap'>
        <table>
          <thead>
            <tr>
              <th>Recorded</th>
              <th>Company</th>
              <th>Position</th>
              <th>Slug</th>
              <th>Notes</th>
            </tr>
          </thead>
          <tbody>{''.join(record_rows)}</tbody>
        </table>
      </div>
    </section>
  </div>

  <script>
    const detailForm = document.getElementById('detail-form');
    const detailStatus = document.getElementById('detail-status');
    const detailButtons = document.querySelectorAll('.details-toggle');
    const recordsSearch = document.getElementById('records-search');
    const recordsSearchCount = document.getElementById('records-search-count');
    const summaryRows = Array.from(document.querySelectorAll('tr.summary-row'));
    const emptyRecordsRow = document.getElementById('empty-records-row');

    detailForm.addEventListener('submit', async (event) => {{
      event.preventDefault();
      detailStatus.textContent = 'Saving...';

      const payload = Object.fromEntries(new FormData(detailForm).entries());
      try {{
        const response = await fetch('/api/application-records', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(payload),
        }});

        const body = await response.json();
        if (!response.ok) {{
          throw new Error(body.detail || 'Unable to save detail');
        }}

        detailStatus.textContent = `Saved record for ${{body.company}} — ${{body.position}}`;
        detailForm.reset();
        window.location.reload();
      }} catch (error) {{
        detailStatus.textContent = `Error: ${{error.message}}`;
      }}
    }});

    detailButtons.forEach((button) => {{
      button.addEventListener('click', () => {{
        const target = button.getAttribute('data-target');
        const row = document.getElementById(target);
        if (!row) return;
        row.classList.toggle('open');
        button.textContent = row.classList.contains('open') ? 'Hide details' : 'View details';
      }});
    }});

    const applySearchFilter = () => {{
      const query = (recordsSearch?.value || '').trim().toLowerCase();
      let visible = 0;

      summaryRows.forEach((summaryRow) => {{
        const detailTarget = summaryRow.getAttribute('data-detail-target');
        const detailRow = detailTarget ? document.getElementById(detailTarget) : null;
        const haystack = (`${{summaryRow.textContent || ''}} ${{detailRow?.textContent || ''}}`).toLowerCase();
        const matches = !query || haystack.includes(query);

        summaryRow.style.display = matches ? '' : 'none';
        if (detailRow) {{
          if (!matches) {{
            detailRow.classList.remove('open');
            detailRow.style.display = 'none';
            const toggleBtn = summaryRow.querySelector('.details-toggle');
            if (toggleBtn) toggleBtn.textContent = 'View details';
          }} else {{
            detailRow.style.display = '';
          }}
        }}

        if (matches) visible += 1;
      }});

      if (recordsSearchCount) {{
        recordsSearchCount.textContent = `${{visible}} result${{visible === 1 ? '' : 's'}}`;
      }}

      if (emptyRecordsRow) {{
        if (summaryRows.length === 0) {{
          emptyRecordsRow.style.display = '';
        }} else {{
          emptyRecordsRow.style.display = visible === 0 ? '' : 'none';
        }}
      }}
    }};

    recordsSearch?.addEventListener('input', applySearchFilter);
    applySearchFilter();
  </script>
</body>
</html>"""


def render_job_actions_page() -> str:
    generated = now_timestamp()
    return f"""<!doctype html>
<html lang='en'>
<head>
  <meta charset='utf-8'>
  <meta name='viewport' content='width=device-width, initial-scale=1'>
  <title>Job Actions</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f4f1ea;
      --panel: rgba(255, 255, 255, 0.9);
      --ink: #1f2937;
      --muted: #667085;
      --line: #d6d3cc;
      --accent: #0f766e;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      color: var(--ink);
      background:
        radial-gradient(circle at top left, rgba(15, 118, 110, 0.14), transparent 30%),
        radial-gradient(circle at top right, rgba(29, 78, 216, 0.10), transparent 25%),
        var(--bg);
    }}
    .wrap {{ max-width: 1200px; margin: 0 auto; padding: 28px; }}
    h1 {{ margin: 0 0 8px; font-size: 34px; letter-spacing: -0.03em; }}
    .sub {{ color: var(--muted); margin-bottom: 16px; }}
    .topline {{ display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; color: var(--muted); font-size: 14px; margin-bottom: 16px; }}
    .topline a {{ color: var(--accent); text-decoration: none; font-weight: 700; }}
    .topline a:hover {{ text-decoration: underline; }}
    .panel {{ background: var(--panel); border: 1px solid var(--line); border-radius: 18px; overflow: hidden; box-shadow: 0 20px 50px rgba(15, 23, 42, 0.08); margin-bottom: 18px; }}
    .panel-header {{ padding: 16px 18px; border-bottom: 1px solid var(--line); }}
    .panel-header h2 {{ margin: 0; font-size: 18px; }}
    .panel-header p {{ margin: 6px 0 0; color: var(--muted); font-size: 14px; }}
    .form-grid {{ display: grid; grid-template-columns: repeat(12, 1fr); gap: 12px; padding: 18px; }}
    .field {{ grid-column: span 4; display: flex; flex-direction: column; gap: 6px; }}
    .field.wide {{ grid-column: span 6; }}
    .field.full {{ grid-column: 1 / -1; }}
    label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; }}
    input, textarea {{
      width: 100%;
      border: 1px solid #d8d5cf;
      background: #fff;
      color: var(--ink);
      border-radius: 12px;
      padding: 11px 12px;
      font: inherit;
      outline: none;
    }}
    input:focus, textarea:focus {{ border-color: var(--accent); box-shadow: 0 0 0 3px rgba(15, 118, 110, 0.14); }}
    textarea {{ min-height: 92px; resize: vertical; }}
    .actions {{ grid-column: 1 / -1; display: flex; justify-content: flex-end; gap: 10px; }}
    button {{
      border: 0;
      border-radius: 999px;
      padding: 12px 18px;
      background: linear-gradient(135deg, #0f766e, #115e59);
      color: #fff;
      font-weight: 700;
      cursor: pointer;
      box-shadow: 0 12px 24px rgba(15, 118, 110, 0.22);
    }}
    button:hover {{ filter: brightness(1.05); }}
    .note {{ color: var(--muted); font-size: 13px; padding: 0 18px 16px; }}
    .status {{ padding: 0 18px 18px; color: var(--muted); font-size: 14px; }}
    .pipeline-stages {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 0;
    }}
    .stage-card {{
      padding: 20px 22px;
      border-right: 1px solid var(--line);
      display: flex;
      gap: 14px;
      align-items: flex-start;
    }}
    .stage-card:last-child {{ border-right: 0; }}
    .stage-num {{
      width: 32px;
      height: 32px;
      border-radius: 50%;
      background: linear-gradient(135deg, #0f766e, #115e59);
      color: #fff;
      font-weight: 800;
      font-size: 14px;
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      margin-top: 2px;
    }}
    .stage-body {{ flex: 1; min-width: 0; }}
    .stage-body h3 {{ margin: 0 0 4px; font-size: 16px; }}
    .stage-body p {{ margin: 0 0 12px; color: var(--muted); font-size: 13px; line-height: 1.45; }}
    .stage-inputs {{ display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; }}
    .stage-inputs input {{
      border: 1px solid #d8d5cf;
      border-radius: 10px;
      padding: 9px 12px;
      font: inherit;
      background: #fff;
    }}
    .stage-btn {{
      border: 0;
      border-radius: 999px;
      padding: 10px 18px;
      background: linear-gradient(135deg, #0f766e, #115e59);
      color: #fff;
      font-weight: 700;
      cursor: pointer;
      font-size: 14px;
      box-shadow: 0 8px 18px rgba(15, 118, 110, 0.22);
    }}
    .stage-btn:hover {{ filter: brightness(1.06); }}
    .stage-btn:disabled {{ opacity: 0.55; cursor: not-allowed; filter: none; }}
    .stage-status {{
      margin-top: 10px;
      font-size: 13px;
      color: var(--muted);
      word-break: break-word;
    }}
    @media (max-width: 960px) {{
      .pipeline-stages {{ grid-template-columns: 1fr; }}
      .stage-card {{ border-right: 0; border-bottom: 1px solid var(--line); }}
      .stage-card:last-child {{ border-bottom: 0; }}
      .field, .field.wide {{ grid-column: 1 / -1; }}
    }}
  </style>
</head>
<body>
  <div class='wrap'>
    <h1>Job Actions</h1>
    <div class='sub'>Create records, mark submissions, and queue single-link auto-apply runs from one place.</div>
    <div class='topline'>
      <div>Generated {escape(generated)}</div>
      <div><a href='/'>Job Tracker</a> • <a href='/application-notes'>Application Notes</a> • <a href='/manual-assist'>Manual Assist</a> • <a href='/profile'>Profile</a></div>
    </div>

    <section class='panel'>
      <div class='panel-header'>
        <h2>Pipeline Stages</h2>
        <p>Run Scout, Build, or Submit stages for all eligible jobs. Each stage launches in the background — check scripts/logs/ for output.</p>
      </div>
      <div class='pipeline-stages'>

        <div class='stage-card'>
          <div class='stage-num'>1</div>
          <div class='stage-body'>
            <h3>Scout</h3>
            <p>Search job boards for new openings and save them to data/jobs/.</p>
            <div class='stage-inputs'>
              <input id='scout-keywords' placeholder='Keywords (e.g. Software Engineer)'>
              <input id='scout-location' placeholder='Location (e.g. Seattle, WA)'>
            </div>
            <button type='button' class='stage-btn' id='scout-btn'>Run Scout</button>
            <div class='stage-status' id='scout-status'></div>
          </div>
        </div>

        <div class='stage-card'>
          <div class='stage-num'>2</div>
          <div class='stage-body'>
            <h3>Build</h3>
            <p>Generate tailored resume + cover letter for all <strong>scouted</strong> jobs.</p>
            <button type='button' class='stage-btn' id='build-btn'>Run Build</button>
            <div class='stage-status' id='build-status'></div>
          </div>
        </div>

        <div class='stage-card'>
          <div class='stage-num'>3</div>
          <div class='stage-body'>
            <h3>Submit</h3>
            <p>Fill and submit application forms for all <strong>built</strong> jobs.</p>
            <button type='button' class='stage-btn' id='submit-btn'>Run Submit</button>
            <div class='stage-status' id='submit-status'></div>
          </div>
        </div>

      </div>
    </section>

    <section class='panel'>
      <div class='panel-header'>
        <h2>Create Job Record</h2>
        <p>Creates a new manual job entry under data/jobs and syncs it into the SQLite registry.</p>
      </div>
      <form id='job-form' class='form-grid'>
        <div class='field wide'>
          <label for='company'>Company</label>
          <input id='company' name='company' placeholder='Acme Corp' required>
        </div>
        <div class='field wide'>
          <label for='position'>Position</label>
          <input id='position' name='position' placeholder='Senior Software Engineer' required>
        </div>
        <div class='field wide'>
          <label for='url'>Job URL</label>
          <input id='url' name='url' placeholder='https://...'>
        </div>
        <div class='field'>
          <label for='location'>Location</label>
          <input id='location' name='location' placeholder='Seattle, WA'>
        </div>
        <div class='field'>
          <label for='remote'>Remote</label>
          <input id='remote' name='remote' placeholder='remote / onsite / hybrid'>
        </div>
        <div class='field'>
          <label for='salary_range'>Salary</label>
          <input id='salary_range' name='salary_range' placeholder='$150k - $190k'>
        </div>
        <div class='field full'>
          <label for='notes'>Notes</label>
          <textarea id='notes' name='notes' placeholder='Anything to remember about the role, referral, or follow-up.'></textarea>
        </div>
        <div class='actions'>
          <button type='submit'>Create Job Record</button>
        </div>
      </form>
      <div class='note'>If you do not provide a URL, the tracker stores the row with an internal manual URL so it still shows up in the pipeline.</div>
      <div id='status' class='status'></div>
    </section>

    <section class='panel'>
      <div class='panel-header'>
        <h2>Mark Job as Submitted</h2>
        <p>Updates an existing job record to submitted and stores submission metadata.</p>
      </div>
      <form id='submission-form' class='form-grid'>
        <div class='field wide'>
          <label for='job_ref'>Job slug or URL</label>
          <input id='job_ref' name='job_ref' placeholder='amazon_software-engineer---backend_9e7e5e8c or https://... ' required>
        </div>
        <div class='field'>
          <label for='submitted_at'>Submitted date</label>
          <input id='submitted_at' name='submitted_at' placeholder='YYYY-MM-DD'>
        </div>
        <div class='field'>
          <label for='submitted_via'>Submitted via</label>
          <input id='submitted_via' name='submitted_via' placeholder='LinkedIn / Indeed / Workday'>
        </div>
        <div class='field'>
          <label for='confirmation_number'>Confirmation number</label>
          <input id='confirmation_number' name='confirmation_number' placeholder='Optional confirmation id'>
        </div>
        <div class='field full'>
          <label for='submission_notes'>Submission notes</label>
          <textarea id='submission_notes' name='notes' placeholder='What was submitted, to whom, any follow-up notes, and anything worth remembering.'></textarea>
        </div>
        <div class='actions'>
          <button type='submit'>Mark as Submitted</button>
        </div>
      </form>
      <div id='submission-status' class='status'></div>
    </section>

    <section class='panel'>
      <div class='panel-header'>
        <h2>Auto-apply from job link</h2>
        <p>Paste a job URL to create or find a record, then queue a single-job build + submit run.</p>
      </div>
      <form id='auto-apply-form' class='form-grid'>
        <div class='field full'>
          <label for='auto_url'>Job URL</label>
          <input id='auto_url' name='url' placeholder='https://company.jobs/... or ATS link' required>
        </div>
        <div class='field wide'>
          <label for='auto_company'>Company override (optional)</label>
          <input id='auto_company' name='company' placeholder='Optional: overrides company inferred from URL'>
        </div>
        <div class='field wide'>
          <label for='auto_position'>Position override (optional)</label>
          <input id='auto_position' name='position' placeholder='Optional: overrides position inferred from URL'>
        </div>
        <div class='actions'>
          <button type='submit'>Queue auto-apply</button>
        </div>
      </form>
      <div class='note'>This runs in the background and writes a log entry under scripts/logs for each queued link.</div>
      <div id='auto-apply-status' class='status'></div>
    </section>
  </div>

  <script>
    const form = document.getElementById('job-form');
    const status = document.getElementById('status');
    const submissionForm = document.getElementById('submission-form');
    const submissionStatus = document.getElementById('submission-status');
    const autoApplyForm = document.getElementById('auto-apply-form');
    const autoApplyStatus = document.getElementById('auto-apply-status');

    form.addEventListener('submit', async (event) => {{
      event.preventDefault();
      status.textContent = 'Saving...';

      const payload = Object.fromEntries(new FormData(form).entries());
      try {{
        const response = await fetch('/api/jobs', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(payload),
        }});

        const body = await response.json();
        if (!response.ok) {{
          throw new Error(body.detail || 'Unable to create job record');
        }}

        status.textContent = `Created ${{body.company}} - ${{body.position}}`;
        form.reset();
      }} catch (error) {{
        status.textContent = `Error: ${{error.message}}`;
      }}
    }});

    submissionForm.addEventListener('submit', async (event) => {{
      event.preventDefault();
      submissionStatus.textContent = 'Saving submission...';

      const payload = Object.fromEntries(new FormData(submissionForm).entries());
      try {{
        const response = await fetch('/api/submissions', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(payload),
        }});

        const body = await response.json();
        if (!response.ok) {{
          throw new Error(body.detail || 'Unable to mark submission');
        }}

        submissionStatus.textContent = `Marked submitted for ${{body.company}} - ${{body.position}}`;
        submissionForm.reset();
      }} catch (error) {{
        submissionStatus.textContent = `Error: ${{error.message}}`;
      }}
    }});

    autoApplyForm.addEventListener('submit', async (event) => {{
      event.preventDefault();
      autoApplyStatus.textContent = 'Queueing auto-apply...';

      const payload = Object.fromEntries(new FormData(autoApplyForm).entries());
      try {{
        const response = await fetch('/api/auto-apply-link', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(payload),
        }});

        const body = await response.json();
        if (!response.ok) {{
          throw new Error(body.detail || 'Unable to queue auto-apply');
        }}

        autoApplyStatus.textContent = `Queued for ${{body.company}} - ${{body.position}} (log: ${{body.log_path}})`;
        autoApplyForm.reset();
      }} catch (error) {{
        autoApplyStatus.textContent = `Error: ${{error.message}}`;
      }}
    }});

    const runPipelineStage = async (stage, statusEl, btn) => {{
      const keywords = stage === 'scout' ? (document.getElementById('scout-keywords')?.value.trim() || '') : '';
      const location = stage === 'scout' ? (document.getElementById('scout-location')?.value.trim() || '') : '';

      btn.disabled = true;
      statusEl.textContent = `Starting ${{stage}}…`;

      try {{
        const response = await fetch('/api/pipeline-run', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ stage, keywords, location }}),
        }});

        const body = await response.json();
        if (!response.ok) {{
          throw new Error(body.detail || `Failed to start ${{stage}}`);
        }}

        statusEl.textContent = `Running — log: ${{body.log_path}}`;
      }} catch (error) {{
        statusEl.textContent = `Error: ${{error.message}}`;
      }} finally {{
        btn.disabled = false;
      }}
    }};

    document.getElementById('scout-btn')?.addEventListener('click', () => {{
      const el = document.getElementById('scout-status');
      const btn = document.getElementById('scout-btn');
      runPipelineStage('scout', el, btn);
    }});

    document.getElementById('build-btn')?.addEventListener('click', () => {{
      const el = document.getElementById('build-status');
      const btn = document.getElementById('build-btn');
      runPipelineStage('build', el, btn);
    }});

    document.getElementById('submit-btn')?.addEventListener('click', () => {{
      const el = document.getElementById('submit-status');
      const btn = document.getElementById('submit-btn');
      runPipelineStage('submit', el, btn);
    }});
  </script>
</body>
</html>"""


def render_manual_assist_page(rows: list[dict[str, str]]) -> str:
    generated = now_timestamp()
    options = "".join(
        f"<option value='{escape(row['slug'])}'>{escape(row['company'])} - {escape(row['position'])}</option>"
        for row in rows
    )

    return f"""<!doctype html>
<html lang='en'>
<head>
  <meta charset='utf-8'>
  <meta name='viewport' content='width=device-width, initial-scale=1'>
  <title>Manual Assist</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f3f7fb;
      --panel: #ffffff;
      --ink: #1f2937;
      --muted: #667085;
      --line: #d7dde1;
      --accent: #0f766e;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      color: var(--ink);
      background:
        radial-gradient(circle at top right, rgba(17, 94, 89, 0.1), transparent 30%),
        var(--bg);
    }}
    .wrap {{ max-width: 1100px; margin: 0 auto; padding: 28px; }}
    h1 {{ margin: 0 0 6px; font-size: 34px; letter-spacing: -0.03em; }}
    .sub {{ color: var(--muted); margin-bottom: 16px; }}
    .meta {{ display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; color: var(--muted); font-size: 14px; margin-bottom: 16px; }}
    .meta a {{ color: var(--accent); text-decoration: none; font-weight: 700; }}
    .meta a:hover {{ text-decoration: underline; }}
    .panel {{ background: var(--panel); border: 1px solid var(--line); border-radius: 16px; overflow: hidden; box-shadow: 0 12px 28px rgba(15, 23, 42, 0.06); }}
    .panel-header {{ padding: 16px 18px; border-bottom: 1px solid var(--line); }}
    .panel-header h2 {{ margin: 0; font-size: 20px; }}
    .panel-header p {{ margin: 6px 0 0; color: var(--muted); }}
    .form-grid {{ display: grid; grid-template-columns: repeat(12, 1fr); gap: 12px; padding: 18px; }}
    .field {{ grid-column: span 6; display: flex; flex-direction: column; gap: 6px; }}
    .field.full {{ grid-column: 1 / -1; }}
    label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; }}
    input, textarea {{ width: 100%; border: 1px solid #d8dfe4; border-radius: 12px; padding: 11px 12px; font: inherit; }}
    textarea {{ min-height: 120px; resize: vertical; }}
    .actions {{ grid-column: 1 / -1; display: flex; justify-content: flex-end; }}
    button {{ border: 0; border-radius: 999px; padding: 12px 18px; background: linear-gradient(135deg, #0f766e, #115e59); color: #fff; font-weight: 700; cursor: pointer; }}
    .status {{ padding: 0 18px 18px; color: var(--muted); font-size: 14px; }}
    .answer-wrap {{ padding: 0 18px 18px; }}
    .answer-box {{ white-space: pre-wrap; border: 1px solid #d8dfe4; border-radius: 12px; padding: 12px; background: #f9fbfc; min-height: 120px; }}
    @media (max-width: 960px) {{
      .field {{ grid-column: 1 / -1; }}
    }}
  </style>
</head>
<body>
  <div class='wrap'>
    <h1>Manual Assist</h1>
    <div class='sub'>When auto-apply fails, paste the exact question and get a fast AI draft answer you can edit and submit manually.</div>
    <div class='meta'>
      <div>Generated {escape(generated)} • Jobs loaded: {len(rows)}</div>
      <div><a href='/'>Job Tracker</a> • <a href='/job-actions'>Job Actions</a> • <a href='/application-notes'>Application Notes</a> • <a href='/profile'>Profile</a></div>
    </div>

    <section class='panel'>
      <div class='panel-header'>
        <h2>AI Answer Draft</h2>
        <p>Use a job slug when possible so the draft can reference company and role context.</p>
      </div>
      <form id='manual-assist-form' class='form-grid'>
        <div class='field'>
          <label for='job_ref'>Job slug or URL (optional)</label>
          <input id='job_ref' name='job_ref' list='job-options' placeholder='amazon_software-engineer---backend_9e7e5e8c'>
          <datalist id='job-options'>{options}</datalist>
        </div>
        <div class='field'>
          <label for='context'>Extra context (optional)</label>
          <input id='context' name='context' placeholder='Visa status, years of experience, domain focus, etc.'>
        </div>
        <div class='field full'>
          <label for='question'>Application question</label>
          <textarea id='question' name='question' placeholder='Paste the exact question shown in the form' required></textarea>
        </div>
        <div class='actions'>
          <button type='submit'>Generate AI Answer</button>
        </div>
      </form>
      <div id='manual-assist-status' class='status'></div>
      <div class='answer-wrap'>
        <div id='manual-assist-answer' class='answer-box'>AI answer will appear here.</div>
      </div>
    </section>
  </div>

  <script>
    const form = document.getElementById('manual-assist-form');
    const status = document.getElementById('manual-assist-status');
    const answerBox = document.getElementById('manual-assist-answer');

    form.addEventListener('submit', async (event) => {{
      event.preventDefault();
      status.textContent = 'Generating answer...';

      const payload = Object.fromEntries(new FormData(form).entries());
      try {{
        const response = await fetch('/api/manual-assist-answer', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(payload),
        }});
        const body = await response.json();
        if (!response.ok) {{
          throw new Error(body.detail || 'Unable to generate AI answer');
        }}

        answerBox.textContent = body.answer || '';
        status.textContent = 'Draft ready. Review and edit before submitting in the target form.';
      }} catch (error) {{
        status.textContent = `Error: ${{error.message}}`;
      }}
    }});
  </script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return render_dashboard(job_rows())


@app.get("/job-actions", response_class=HTMLResponse)
def job_actions_page() -> str:
  return render_job_actions_page()


@app.get("/application-notes", response_class=HTMLResponse)
def application_notes_page() -> str:
    rows = job_rows()
    details = application_detail_rows()
    return render_application_notes_page(rows, details)


@app.get("/manual-assist", response_class=HTMLResponse)
def manual_assist_page() -> str:
  return render_manual_assist_page(job_rows())


@app.get("/healthz", response_class=PlainTextResponse)
def healthz() -> str:
    return "ok"


@app.get("/api/jobs")
def api_jobs() -> list[dict[str, str]]:
    return job_rows()


@app.get("/api/jobs.csv")
def api_jobs_csv() -> Response:
    rows = job_rows()
    columns = [
        "slug",
        "company",
        "position",
        "status",
        "application_stage",
        "location",
        "remote",
        "salary_range",
        "source",
        "search_priority",
        "date_posted",
        "date_scouted",
        "apply_url",
        "submitted_at",
        "submitted_via",
        "confirmation_number",
        "notes",
        "last_status_date",
        "last_status_note",
    ]

    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)

    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="job_tracker.csv"'},
    )


@app.get("/api/application-records")
def api_application_records() -> list[dict[str, str]]:
    return application_detail_rows()


@app.post("/api/jobs")
def api_create_job(payload: JobCreate) -> dict[str, str]:
    return create_manual_job(payload)


@app.post("/api/submissions")
def api_record_submission(payload: SubmissionRecord) -> dict[str, str]:
    return record_submission(payload)


@app.post("/api/application-records")
def api_record_application_detail(payload: ApplicationDetailRecord) -> dict[str, str]:
    return record_application_detail(payload)


@app.post("/api/application-stage")
def api_record_application_stage(payload: ApplicationStageRecord) -> dict[str, str]:
  return record_application_stage(payload)


@app.post("/api/auto-apply-link")
def api_auto_apply_link(payload: AutoApplyLinkRequest) -> dict[str, str]:
    return queue_auto_apply_from_link(payload)


@app.post("/api/pipeline-run")
def api_pipeline_run(payload: PipelineRunRequest) -> dict[str, str]:
    stage = payload.stage.strip().lower()
    if stage not in {"scout", "build", "submit"}:
        raise HTTPException(status_code=400, detail="stage must be 'scout', 'build', or 'submit'")
    log_path = launch_pipeline_stage(
        stage,
        keywords=(payload.keywords or "").strip(),
        location=(payload.location or "").strip(),
    )
    return {"stage": stage, "status": "queued", "log_path": log_path}


@app.post("/api/manual-assist-answer")
def api_manual_assist_answer(payload: ManualAssistRequest) -> dict[str, str]:
  return generate_manual_assist_answer(payload)


# ---------------------------------------------------------------------------
# Profile / Knowledge-base page
# ---------------------------------------------------------------------------

# Template files left behind by setup.md for future manual additions —
# never real candidate data, so they must never render as a real entry here
# (this profile page is a review/edit surface a human reads) or get selected
# as content by the build agent. See knowledge/experience/example-role.yaml
# and knowledge/projects/example-project.yaml.
_TEMPLATE_FILE_STEMS = {"example-role", "example-project"}


def _load_experience_files() -> list[dict[str, Any]]:
    exp_dir = KNOWLEDGE_DIR / "experience"
    results = []
    if exp_dir.exists():
        for f in sorted(exp_dir.glob("*.yaml")):
            if f.stem in _TEMPLATE_FILE_STEMS:
                continue
            data = yaml.safe_load(f.read_text()) or {}
            results.append({"slug": f.stem, "data": data})
    return results


def _load_project_files() -> list[dict[str, Any]]:
    proj_dir = KNOWLEDGE_DIR / "projects"
    results = []
    if proj_dir.exists():
        for f in sorted(proj_dir.glob("*.yaml")):
            if f.stem in _TEMPLATE_FILE_STEMS:
                continue
            data = yaml.safe_load(f.read_text()) or {}
            results.append({"slug": f.stem, "data": data})
    return results


def render_profile_page() -> str:
    generated = now_timestamp()

    profile     = yaml.safe_load((KNOWLEDGE_DIR / "profile.yaml").read_text())     if (KNOWLEDGE_DIR / "profile.yaml").exists()     else {}
    skills      = yaml.safe_load((KNOWLEDGE_DIR / "skills.yaml").read_text())      if (KNOWLEDGE_DIR / "skills.yaml").exists()      else {}
    personality = yaml.safe_load((KNOWLEDGE_DIR / "personality.yaml").read_text()) if (KNOWLEDGE_DIR / "personality.yaml").exists() else {}
    experiences = _load_experience_files()
    projects    = _load_project_files()

    def yaml_block(section_key: str, data: Any) -> str:
        raw = yaml.dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False) if data else ""
        return (
            f"<div class='editor-block' id='block-{escape(section_key)}'>"
            f"<textarea class='yaml-area' data-section='{escape(section_key)}'>{escape(raw)}</textarea>"
            f"<div class='editor-actions'>"
            f"<button type='button' class='save-btn' data-section='{escape(section_key)}'>Save</button>"
            f"<span class='save-feedback' data-section='{escape(section_key)}'></span>"
            "</div></div>"
        )

    def _exp_block(e: dict) -> str:
        slug = e["slug"]
        title = escape(e["data"].get("title", slug))
        company = escape(e["data"].get("company", ""))
        fn = escape(slug)
        heading = f"{title} — {company}" if company else title
        return (
            f"<div id='exp-{fn}'>"
            f"<h3 style='padding:14px 18px 4px;margin:0'>{heading}</h3>"
            + yaml_block(f"experience/{slug}", e["data"])
            + f"<h3 style='padding:4px 18px 14px;margin:0;font-size:13px;color:var(--muted);font-weight:500'>{fn}.yaml</h3>"
            + "</div>"
        )

    def _proj_block(p: dict) -> str:
        slug = p["slug"]
        fn = escape(slug)
        return (
            f"<div id='proj-{fn}'>"
            + yaml_block(f"projects/{slug}", p["data"])
            + f"<h3 style='padding:4px 18px 14px;margin:0;font-size:13px;color:var(--muted);font-weight:500'>{fn}.yaml</h3>"
            + "</div>"
        )

    exp_html = "".join(_exp_block(e) for e in experiences) or "<p style='padding:18px;color:var(--muted)'>No experience files found in knowledge/experience/.</p>"
    proj_html = "".join(_proj_block(p) for p in projects) or "<p style='padding:18px;color:var(--muted)'>No project files found in knowledge/projects/.</p>"
    nav_exp_links = "".join(f"<a href='#exp-{escape(e['slug'])}'>{escape(e['data'].get('company', e['slug']))}</a>" for e in experiences)
    nav_proj_links = "".join(f"<a href='#proj-{escape(p['slug'])}'>{escape(p['data'].get('name', p['slug']))}</a>" for p in projects)

    return f"""<!doctype html>
<html lang='en'>
<head>
  <meta charset='utf-8'>
  <meta name='viewport' content='width=device-width, initial-scale=1'>
  <title>Profile &amp; Knowledge Base</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f2f4f8;
      --panel: #ffffff;
      --ink: #1f2937;
      --muted: #667085;
      --line: #d7dde1;
      --accent: #0f766e;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; color: var(--ink); background: var(--bg); }}
    .wrap {{ max-width: 1400px; margin: 0 auto; padding: 28px; display: grid; grid-template-columns: 220px 1fr; gap: 24px; align-items: start; }}
    h1 {{ margin: 0 0 4px; font-size: 30px; letter-spacing: -0.03em; grid-column: 1 / -1; }}
    .topbar {{ grid-column: 1 / -1; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 4px; color: var(--muted); font-size: 13px; }}
    .topbar a {{ color: var(--accent); text-decoration: none; font-weight: 700; }}
    .topbar a:hover {{ text-decoration: underline; }}
    .nav {{ position: sticky; top: 24px; background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 14px; box-shadow: 0 8px 20px rgba(15,23,42,0.05); }}
    .nav h4 {{ margin: 0 0 10px; font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: var(--muted); }}
    .nav a {{ display: block; padding: 7px 10px; border-radius: 8px; color: var(--ink); text-decoration: none; font-size: 14px; font-weight: 500; }}
    .nav a:hover {{ background: #f1f7f6; color: var(--accent); }}
    .nav .sep {{ height: 1px; background: var(--line); margin: 8px 0; }}
    .main {{ min-width: 0; }}
    .section-card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 16px; overflow: hidden; margin-bottom: 20px; box-shadow: 0 8px 20px rgba(15,23,42,0.05); }}
    .section-head {{ padding: 14px 18px; border-bottom: 1px solid var(--line); }}
    .section-head h2 {{ margin: 0; font-size: 18px; }}
    .section-head p {{ margin: 4px 0 0; color: var(--muted); font-size: 13px; }}
    .editor-block {{ padding: 16px 18px; }}
    .yaml-area {{ width: 100%; min-height: 200px; font-family: 'SFMono-Regular', 'Menlo', 'Consolas', monospace; font-size: 13px; line-height: 1.6; border: 1px solid var(--line); border-radius: 10px; padding: 12px; resize: vertical; background: #f9fbfc; color: var(--ink); }}
    .yaml-area:focus {{ outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px rgba(15,118,110,0.12); }}
    .editor-actions {{ display: flex; align-items: center; gap: 12px; margin-top: 10px; }}
    .save-btn {{ border: 0; border-radius: 999px; padding: 9px 18px; background: linear-gradient(135deg, #0f766e, #115e59); color: #fff; font-weight: 700; cursor: pointer; font-size: 14px; }}
    .save-btn:hover {{ filter: brightness(1.06); }}
    .save-feedback {{ font-size: 13px; color: var(--muted); }}
    .sub-section {{ border-top: 1px solid var(--line); }}
    .sub-section:first-child {{ border-top: 0; }}
    .sub-section h3 {{ margin: 0; padding: 12px 18px 0; font-size: 15px; font-weight: 700; }}
    .add-new-wrap {{ padding: 18px; }}
    .add-new-wrap input {{ width: 100%; border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; font: inherit; margin-bottom: 10px; }}
    .add-new-wrap textarea {{ width: 100%; min-height: 140px; font-family: 'SFMono-Regular', 'Menlo', 'Consolas', monospace; font-size: 13px; border: 1px solid var(--line); border-radius: 10px; padding: 12px; resize: vertical; background: #f9fbfc; }}
    @media (max-width: 860px) {{ .wrap {{ grid-template-columns: 1fr; }} .nav {{ position: static; }} h1, .topbar {{ grid-column: 1; }} }}
  </style>
</head>
<body>
<div class='wrap'>
  <h1>Profile &amp; Knowledge Base</h1>
  <div class='topbar'>
    <div>Generated {escape(generated)} • {len(experiences)} experience(s) • {len(projects)} project(s)</div>
    <div><a href='/'>Job Tracker</a> • <a href='/job-actions'>Job Actions</a> • <a href='/application-notes'>Application Notes</a> • <a href='/manual-assist'>Manual Assist</a> • <a href='/profile'>Profile</a></div>
  </div>

  <nav class='nav'>
    <h4>Sections</h4>
    <a href='#sec-profile'>Personal &amp; Bio</a>
    <a href='#sec-skills'>Skills</a>
    <a href='#sec-personality'>Personality &amp; History</a>
    <div class='sep'></div>
    <h4 style='margin-top:8px'>Experience</h4>
    {nav_exp_links}
    <div class='sep'></div>
    <h4 style='margin-top:8px'>Projects</h4>
    {nav_proj_links}
    <div class='sep'></div>
    <a href='#sec-new-exp'>+ Add Experience</a>
    <a href='#sec-new-proj'>+ Add Project</a>
  </nav>

  <div class='main'>

    <div class='section-card' id='sec-profile'>
      <div class='section-head'>
        <h2>Personal &amp; Bio</h2>
        <p>Edit contact info, summary, education, and work authorization.</p>
      </div>
      {yaml_block("profile", profile)}
    </div>

    <div class='section-card' id='sec-skills'>
      <div class='section-head'>
        <h2>Skills</h2>
        <p>Languages, frameworks, tools, and proficiency levels.</p>
      </div>
      {yaml_block("skills", skills)}
    </div>

    <div class='section-card' id='sec-personality'>
      <div class='section-head'>
        <h2>Personality &amp; History</h2>
        <p>Your 35 Q&amp;A answers — used by AI to write more authentic cover letters and form responses. Paste them as YAML below and save.</p>
      </div>
      {yaml_block("personality", personality)}
    </div>

    <div class='section-card' id='sec-experience'>
      <div class='section-head'>
        <h2>Work Experience</h2>
        <p>Each block is one YAML file under knowledge/experience/. Edit and save independently.</p>
      </div>
      {exp_html}
    </div>

    <div class='section-card' id='sec-projects'>
      <div class='section-head'>
        <h2>Projects</h2>
        <p>Each block is one YAML file under knowledge/projects/. Edit and save independently.</p>
      </div>
      {proj_html}
    </div>

    <div class='section-card' id='sec-new-exp'>
      <div class='section-head'>
        <h2>+ Add Experience</h2>
        <p>Creates a new YAML file under knowledge/experience/.</p>
      </div>
      <div class='add-new-wrap'>
        <input id='new-exp-slug' placeholder='File name (e.g. google-swe-2025 — no spaces, no .yaml)'>
        <textarea id='new-exp-yaml' placeholder='company: "Acme Corp"\ntitle: "Software Engineer"\nstart_date: "Jan 2025"\nend_date: "Present"\nbullets:\n  - "What you did"'></textarea>
        <div class='editor-actions' style='margin-top:10px'>
          <button type='button' id='add-exp-btn' class='save-btn'>Create Experience</button>
          <span id='add-exp-feedback' class='save-feedback'></span>
        </div>
      </div>
    </div>

    <div class='section-card' id='sec-new-proj'>
      <div class='section-head'>
        <h2>+ Add Project</h2>
        <p>Creates a new YAML file under knowledge/projects/.</p>
      </div>
      <div class='add-new-wrap'>
        <input id='new-proj-slug' placeholder='File name (e.g. my-cool-app — no spaces, no .yaml)'>
        <textarea id='new-proj-yaml' placeholder='name: "My Cool App"\ntype: "personal"\nsummary: >-\n  Short description of the project.\nbullets:\n  - "What you built"'></textarea>
        <div class='editor-actions' style='margin-top:10px'>
          <button type='button' id='add-proj-btn' class='save-btn'>Create Project</button>
          <span id='add-proj-feedback' class='save-feedback'></span>
        </div>
      </div>
    </div>

  </div>
</div>

<script>
  document.querySelectorAll('.save-btn').forEach((btn) => {{
    btn.addEventListener('click', async () => {{
      const section = btn.getAttribute('data-section');
      const area = document.querySelector(`.yaml-area[data-section='${{section}}']`);
      const feedback = document.querySelector(`.save-feedback[data-section='${{section}}']`);
      if (!area || !section) return;

      feedback.textContent = 'Saving...';
      try {{
        const res = await fetch('/api/profile/save', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ section, yaml_content: area.value }}),
        }});
        const body = await res.json();
        if (!res.ok) throw new Error(body.detail || 'Save failed');
        feedback.textContent = 'Saved ✓';
        setTimeout(() => {{ feedback.textContent = ''; }}, 1800);
      }} catch (err) {{
        feedback.textContent = `Error: ${{err.message}}`;
      }}
    }});
  }});

  const addNew = async (slugId, yamlId, feedbackId, prefix) => {{
    const slug = document.getElementById(slugId)?.value.trim().replace(/\\.yaml$/, '').replace(/[^a-z0-9_-]/gi, '-');
    const yaml = document.getElementById(yamlId)?.value;
    const feedback = document.getElementById(feedbackId);

    if (!slug) {{ feedback.textContent = 'Provide a file name.'; return; }}

    feedback.textContent = 'Creating...';
    try {{
      const res = await fetch('/api/profile/save', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ section: `${{prefix}}/${{slug}}`, yaml_content: yaml || '' }}),
      }});
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail || 'Create failed');
      feedback.textContent = 'Created — reloading...';
      setTimeout(() => window.location.reload(), 700);
    }} catch (err) {{
      feedback.textContent = `Error: ${{err.message}}`;
    }}
  }};

  document.getElementById('add-exp-btn')?.addEventListener('click', () =>
    addNew('new-exp-slug', 'new-exp-yaml', 'add-exp-feedback', 'experience')
  );
  document.getElementById('add-proj-btn')?.addEventListener('click', () =>
    addNew('new-proj-slug', 'new-proj-yaml', 'add-proj-feedback', 'projects')
  );
</script>
</body>
</html>"""


@app.get("/profile", response_class=HTMLResponse)
def profile_page() -> str:
    return render_profile_page()


@app.get("/api/profile/{section:path}")
def api_profile_get(section: str) -> dict[str, Any]:
    data = load_knowledge_section(section)
    return {"section": section, "data": data}


@app.post("/api/profile/save")
def api_profile_save(payload: ProfileSectionSave) -> dict[str, str]:
    save_knowledge_section(payload.section, payload.yaml_content)
    return {"section": payload.section, "status": "saved"}



if __name__ == "__main__":
    import uvicorn

    uvicorn.run("job_tracker_app:app", app_dir=str(Path(__file__).resolve().parent), reload=True)
