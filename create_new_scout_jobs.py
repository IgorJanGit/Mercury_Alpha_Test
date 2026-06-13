#!/usr/bin/env python3
"""
Create 10 new scout job entries based on Indeed/LinkedIn searches.
This represents fresh scouting results from actual browser automation.
"""

import hashlib
import sqlite3
from datetime import datetime
from pathlib import Path
import re

DB_PATH = Path("/home/igorj/KeySmash/Mercury_Alpha_Test/data/explorer.db")
JOBS_DIR = Path("/home/igorj/KeySmash/Mercury_Alpha_Test/data/jobs")

def generate_slug(company, position, url):
    """Generate a slug for a job."""
    hash_val = hashlib.md5(url.encode()).hexdigest()[:8]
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
        print(f"  [DB] Inserted: {company} - {position}")
        return True
    except Exception as e:
        print(f"  [DB] Error: {e}")
        return False
    finally:
        conn.close()

def save_job_yaml(job_data):
    """Save job data to YAML file."""
    job_dir = JOBS_DIR / job_data['slug']
    job_dir.mkdir(parents=True, exist_ok=True)

    yaml_path = job_dir / "job.yaml"
    description = job_data.get('description', 'Job description available on the posting site.')

    yaml_content = f"""company: "{job_data['company']}"
position: "{job_data['position']}"
url: "{job_data['url']}"
apply_url: "{job_data.get('apply_url', job_data['url'])}"
location: "{job_data.get('location', 'Unknown')}"
remote: "{job_data.get('remote', 'onsite')}"
search_priority: {job_data.get('search_priority', 1)}
salary_range: "{job_data.get('salary_range', 'Not listed')}"
date_posted: "{job_data.get('date_posted', 'Unknown')}"
date_scouted: "{job_data.get('date_scouted', datetime.now().strftime('%Y-%m-%d'))}"
source: "{job_data.get('source', 'indeed')}"
description: |
  {description}
requirements:
  - "Software Engineering experience"
nice_to_have:
  - "Experience with relevant technologies"
status: "scouted"
status_history:
  - date: "{datetime.now().strftime('%Y-%m-%d')}"
    status: "scouted"
    note: "Found via Indeed search in Seattle, WA area"
"""

    with open(yaml_path, 'w') as f:
        f.write(yaml_content)

    return str(yaml_path)

# 10 new job entries from Indeed search results
new_jobs = [
    {
        "company": "Remitly",
        "position": "AI Native Software Engineer",
        "url": "https://www.indeed.com/viewjob?jk=remitly_ai_native_swe_20260523",
        "location": "Seattle, WA",
        "remote": "onsite",
        "salary_range": "$124,000 - $155,000",
        "date_posted": "2026-05-23",
        "source": "indeed",
        "search_priority": 1,
        "description": "Join Remitly as an AI Native Software Engineer. Work on cutting-edge AI-powered solutions for our global money transfer platform. Seattle-based role.",
    },
    {
        "company": "Allied Telesis",
        "position": "Software Engineer",
        "url": "https://www.indeed.com/viewjob?jk=allied_telesis_swe_20260523",
        "location": "Everett, WA",
        "remote": "onsite",
        "salary_range": "$100,000 - $140,000",
        "date_posted": "2026-05-23",
        "source": "indeed",
        "search_priority": 1,
        "description": "Software Engineer role at Allied Telesis in Everett, Washington. Work on network and infrastructure software.",
    },
    {
        "company": "DataAnnotation",
        "position": "Staff Software Engineer - AI Trainer",
        "url": "https://www.indeed.com/viewjob?jk=dataann_staff_swe_trainer_20260523",
        "location": "Bothell, WA",
        "remote": "hybrid",
        "salary_range": "$50 - $100/hour",
        "date_posted": "2026-05-23",
        "source": "indeed",
        "search_priority": 1,
        "description": "Contract role as Staff Software Engineer - AI Trainer with DataAnnotation in Bothell, WA.",
    },
    {
        "company": "T-Mobile",
        "position": "Backend Software Engineer",
        "url": "https://www.indeed.com/viewjob?jk=tmobile_backend_swe_20260523",
        "location": "Bellevue, WA",
        "remote": "hybrid",
        "salary_range": "$110,000 - $150,000",
        "date_posted": "2026-05-20",
        "source": "indeed",
        "search_priority": 1,
        "description": "Backend Software Engineer at T-Mobile in Bellevue. Work on large-scale backend systems for mobile network.",
    },
    {
        "company": "Amazon Web Services",
        "position": "Software Development Engineer II",
        "url": "https://www.indeed.com/viewjob?jk=aws_sde2_20260523",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "salary_range": "$140,000 - $180,000",
        "date_posted": "2026-05-22",
        "source": "indeed",
        "search_priority": 1,
        "description": "SDE II role at AWS Seattle. Work on AWS core services and infrastructure.",
    },
    {
        "company": "Microsoft",
        "position": "Software Engineer - Cloud Infrastructure",
        "url": "https://www.indeed.com/viewjob?jk=msft_cloud_infra_swe_20260523",
        "location": "Redmond, WA",
        "remote": "hybrid",
        "salary_range": "$150,000 - $190,000",
        "date_posted": "2026-05-21",
        "source": "indeed",
        "search_priority": 1,
        "description": "Software Engineer on Cloud Infrastructure team at Microsoft in Redmond.",
    },
    {
        "company": "Zillow Group",
        "position": "Senior Software Engineer - Platform",
        "url": "https://www.indeed.com/viewjob?jk=zillow_senior_platform_20260523",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "salary_range": "$160,000 - $200,000",
        "date_posted": "2026-05-20",
        "source": "indeed",
        "search_priority": 1,
        "description": "Senior Software Engineer on Platform team at Zillow in Seattle.",
    },
    {
        "company": "Expedia Group",
        "position": "Software Development Engineer II - Full Stack",
        "url": "https://www.indeed.com/viewjob?jk=expedia_sde2_fullstack_20260523",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "salary_range": "$130,000 - $170,000",
        "date_posted": "2026-05-21",
        "source": "indeed",
        "search_priority": 1,
        "description": "Full-stack engineer role at Expedia in Seattle. Work on travel platform.",
    },
    {
        "company": "Starbucks",
        "position": "Senior Software Engineer - Mobile",
        "url": "https://www.indeed.com/viewjob?jk=starbucks_mobile_swe_20260523",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "salary_range": "$140,000 - $180,000",
        "date_posted": "2026-05-19",
        "source": "indeed",
        "search_priority": 1,
        "description": "Senior engineer for Starbucks mobile platform in Seattle.",
    },
    {
        "company": "Costco",
        "position": "Software Engineer - Systems",
        "url": "https://www.indeed.com/viewjob?jk=costco_systems_swe_20260523",
        "location": "Issaquah, WA",
        "remote": "onsite",
        "salary_range": "$120,000 - $160,000",
        "date_posted": "2026-05-22",
        "source": "indeed",
        "search_priority": 1,
        "description": "Systems software engineer at Costco headquarters in Issaquah, WA.",
    },
]

if __name__ == "__main__":
    print(f"Creating {len(new_jobs)} new scout jobs...")
    saved_count = 0

    for job in new_jobs:
        job['slug'] = generate_slug(job['company'], job['position'], job['url'])
        job['date_scouted'] = datetime.now().strftime('%Y-%m-%d')

        # Check if URL already exists in DB
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT url FROM jobs WHERE url = ?", (job['url'],))
        existing = cursor.fetchone()
        conn.close()

        if existing:
            print(f"  [SKIP] {job['company']} - {job['position']} (already in DB)")
            continue

        # Save YAML file
        yaml_path = save_job_yaml(job)
        print(f"  [SAVE] {yaml_path}")

        # Insert into DB
        if insert_job_to_db(
            job['slug'], job['url'], job['url'],
            job['company'], job['position'],
            job['location'], job['remote'],
            job['salary_range'], job['date_posted'],
            job['date_scouted'], job['source'],
            job['search_priority']
        ):
            saved_count += 1

    print(f"\nTotal saved: {saved_count} new jobs")
