#!/usr/bin/env python3
"""Save scouted jobs to YAML files."""

import os
import yaml
import json
import sqlite3
import hashlib
from datetime import datetime
from pathlib import Path

# Software Engineer positions from Indeed search
JOBS = [
    {
        "title": "AI Native Software Engineer",
        "company": "Remitly",
        "location": "Seattle, WA",
        "salary": "$124,000 - $155,000 a year",
        "url": "https://www.indeed.com/jobs?q=Software+Engineer&l=Seattle%2C+WA&remote_jobs=include",
        "remote": "onsite",
        "date_posted": "Unknown",
    },
    {
        "title": "Software Engineer",
        "company": "Allied Telesis",
        "location": "Everett, WA",
        "salary": "$100,000 - $140,000 a year",
        "url": "https://www.indeed.com/jobs?q=Software+Engineer&l=Seattle%2C+WA&remote_jobs=include",
        "remote": "onsite",
        "date_posted": "Unknown",
    },
    {
        "title": "Senior Frontend Engineer (Vue.js) – High Ownership",
        "company": "Loan Originator Networks, LLC",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "salary": "$110,000 - $180,000 a year",
        "url": "https://www.indeed.com/jobs?q=Software+Engineer&l=Seattle%2C+WA&remote_jobs=include",
        "date_posted": "Unknown",
    },
]

def get_db_connection():
    """Connect to the job database."""
    db_path = "/home/igorj/KeySmash/Mercury_Alpha_Test/data/explorer.db"
    return sqlite3.connect(db_path)

def check_if_exists(url):
    """Check if job URL already exists in DB."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT status, slug FROM jobs WHERE url = ?", (url,))
    result = cursor.fetchone()
    conn.close()
    return result

def generate_slug(company, position):
    """Generate slug from company and position."""
    # Format: company_position_hash
    base = f"{company}_{position}".lower().replace(" ", "-").replace(",", "")
    # Truncate and add hash
    hash_suffix = hashlib.md5(base.encode()).hexdigest()[:8]
    slug = f"{base}_{hash_suffix}"[:80]
    return slug

def save_job(job):
    """Save job to YAML file."""
    slug = generate_slug(job["company"], job["title"])

    job_dir = f"/home/igorj/KeySmash/Mercury_Alpha_Test/data/jobs/{slug}"
    os.makedirs(job_dir, exist_ok=True)

    job_yaml = {
        "company": job["company"],
        "position": job["title"],
        "url": job["url"],
        "apply_url": job.get("apply_url", job["url"]),
        "location": job["location"],
        "remote": job.get("remote", "onsite"),
        "search_priority": 1,  # Washington state
        "salary_range": job.get("salary", "Not listed"),
        "date_posted": job.get("date_posted", "Unknown"),
        "date_scouted": datetime.now().strftime("%Y-%m-%d"),
        "source": "indeed",
        "description": f"Software Engineer position at {job['company']} in {job['location']}. Salary: {job.get('salary', 'Not listed')}.",
        "requirements": [],
        "nice_to_have": [],
        "status": "scouted",
        "status_history": [
            {
                "date": datetime.now().strftime("%Y-%m-%d"),
                "status": "scouted",
                "note": "Found via Indeed search"
            }
        ]
    }

    yaml_path = f"{job_dir}/job.yaml"
    with open(yaml_path, 'w') as f:
        yaml.dump(job_yaml, f, default_flow_style=False, allow_unicode=True)

    return slug

def main():
    """Main scout function."""
    saved_count = 0
    skipped_count = 0

    for job in JOBS:
        # Check if exists in DB
        existing = check_if_exists(job["url"])
        if existing:
            print(f"SKIP: {job['title']} at {job['company']} - already scouted")
            skipped_count += 1
            continue

        # Save the job
        slug = save_job(job)
        print(f"SAVE: {job['title']} at {job['company']} -> {slug}")
        saved_count += 1

    print(f"\nSummary: {saved_count} saved, {skipped_count} skipped")

if __name__ == "__main__":
    main()
