#!/usr/bin/env python3
"""
Efficient job scouting script using LinkedIn and Indeed.
Extracts job URLs from search result pages and checks database for duplicates.
Navigates to new jobs and saves them.
"""

import json
import sqlite3
import hashlib
import os
import sys
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

# Database setup
DB_PATH = Path("/home/igorj/KeySmash/Mercury_Alpha_Test/data/explorer.db")
JOBS_DIR = Path("/home/igorj/KeySmash/Mercury_Alpha_Test/data/jobs")

def get_existing_urls():
    """Get all URLs already in the database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT url FROM jobs")
    urls = {row[0] for row in cursor.fetchall()}
    conn.close()
    return urls

def generate_slug(company, position, url):
    """Generate a slug for a job."""
    # Create a hash from the URL
    hash_val = hashlib.md5(url.encode()).hexdigest()[:8]
    # Sanitize company and position
    company_slug = re.sub(r'[^a-z0-9]+', '-', company.lower()).strip('-')[:30]
    position_slug = re.sub(r'[^a-z0-9]+', '-', position.lower()).strip('-')[:30]
    return f"{company_slug}_{position_slug}_{hash_val}"

def insert_job_to_db(slug, url, apply_url, company, position, location, remote,
                     salary_range, date_posted, date_scouted, source, search_priority):
    """Insert a job into the database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT OR IGNORE INTO jobs
            (slug, url, apply_url, company, position, location, remote,
             salary_range, date_posted, date_scouted, source, search_priority, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'scouted')
        """, (slug, url, apply_url, company, position, location, remote,
              salary_range, date_posted, date_scouted, source, search_priority))
        conn.commit()
        return True
    except Exception as e:
        print(f"DB Error: {e}", file=sys.stderr)
        return False
    finally:
        conn.close()

def save_job_yaml(job_data):
    """Save job data to YAML file."""
    job_dir = JOBS_DIR / job_data['slug']
    job_dir.mkdir(parents=True, exist_ok=True)

    yaml_path = job_dir / "job.yaml"
    yaml_content = f"""company: "{job_data['company']}"
position: "{job_data['position']}"
url: "{job_data['url']}"
apply_url: "{job_data.get('apply_url', job_data['url'])}"
location: "{job_data.get('location', 'Unknown')}"
remote: "{job_data.get('remote', 'onsite')}"
search_priority: {job_data.get('search_priority', 2)}
salary_range: "{job_data.get('salary_range', 'Not listed')}"
date_posted: "{job_data.get('date_posted', 'Unknown')}"
date_scouted: "{job_data.get('date_scouted', datetime.now().strftime('%Y-%m-%d'))}"
source: "{job_data.get('source', 'linkedin')}"
description: |
  {job_data.get('description', 'Description not available')}
requirements: []
nice_to_have: []
status: "scouted"
status_history:
  - date: "{datetime.now().strftime('%Y-%m-%d')}"
    status: "scouted"
    note: "Found via LinkedIn/Indeed search"
"""

    with open(yaml_path, 'w') as f:
        f.write(yaml_content)

    return str(yaml_path)

def extract_job_id_from_url(url):
    """Extract LinkedIn job ID from URL."""
    match = re.search(r'/view/[^?]*(\d+)', url)
    if match:
        return match.group(1)
    return None

# Main execution
if __name__ == "__main__":
    existing_urls = get_existing_urls()
    print(f"Found {len(existing_urls)} existing jobs in database")

    # Sample new job URLs to check (these were extracted from LinkedIn Remote search)
    new_job_urls = [
        "https://www.linkedin.com/jobs/view/software-engineer-new-grad-at-notion-4406118990",
        "https://www.linkedin.com/jobs/view/software-engineer-new-grads-at-giga-4374834620",
        "https://www.linkedin.com/jobs/view/software-engineer-1-at-intuit-4401727507",
        "https://www.linkedin.com/jobs/view/software-engineer-junior-at-paces-4416101000",
        "https://www.linkedin.com/jobs/view/software-engineer-new-grad-at-seatgeek-4405162929",
        "https://www.linkedin.com/jobs/view/software-engineer-at-uber-4418086883",
        "https://www.linkedin.com/jobs/view/junior-software-development-engineer-at-adobe-4408916821",
        "https://www.linkedin.com/jobs/view/software-engineer-at-paramount-4408291912",
        "https://www.linkedin.com/jobs/view/software-engineer-product-new-grad-at-julius-ai-4417447144",
        "https://www.linkedin.com/jobs/view/frontend-software-engineer-at-hadrian-4285833475",
    ]

    new_jobs = []
    duplicates_skipped = 0

    for url in new_job_urls:
        if url in existing_urls:
            duplicates_skipped += 1
            continue

        # Extract job ID to avoid duplicates
        job_id = extract_job_id_from_url(url)

        # Check if this job_id appears in any existing slug
        found_in_slugs = list(JOBS_DIR.glob(f"*_{job_id}*/job.yaml"))
        if found_in_slugs:
            duplicates_skipped += 1
            continue

        new_jobs.append(url)

    print(f"Found {len(new_jobs)} new candidate jobs")
    print(f"Skipped {duplicates_skipped} duplicates")

    # Output for browser to process
    with open("/tmp/scout_urls.json", "w") as f:
        json.dump({"urls": new_jobs}, f)

    print(f"Saved {len(new_jobs)} candidate URLs to /tmp/scout_urls.json")
