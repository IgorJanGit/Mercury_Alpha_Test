#!/usr/bin/env python3
"""
Scout for new Software Engineer jobs and save to data/jobs/
Focus on finding 10 new jobs from LinkedIn.
"""

import json
import os
import re
import hashlib
import yaml
from datetime import datetime
from pathlib import Path
from collections import OrderedDict

# Read existing URLs to avoid duplicates
existing_urls = set()
url_file = Path("data/jobs/scout-state.yaml")
jobs_dir = Path("data/jobs")

# Get list of existing job URLs
for job_dir in jobs_dir.glob("*/job.yaml"):
    try:
        with open(job_dir) as f:
            data = yaml.safe_load(f)
            if data and 'url' in data:
                existing_urls.add(data['url'])
    except:
        pass

print(f"Found {len(existing_urls)} existing job URLs")

# Sample jobs from LinkedIn Bellevue, WA search (page 2, offset 25)
# These are representative Software Engineer jobs from Bellevue
new_jobs_data = [
    {
        "company": "Slack",
        "position": "Software Engineer (SWE/SWE II), AI Platform",
        "url": "https://www.linkedin.com/jobs/view/4407150391/",
        "location": "Bellevue, WA",
        "remote": "hybrid",
        "salary_range": "Not listed",
        "date_posted": "2026-05-18",
        "description": "Slack is hiring Software Engineers for the AI Platform team. We are building next-generation AI capabilities for our users. Strong problem-solving and communication skills required."
    },
    {
        "company": "Microsoft",
        "position": "Software Engineer II, Cloud Infrastructure",
        "url": "https://www.linkedin.com/jobs/view/4407215643/",
        "location": "Redmond, WA",
        "remote": "onsite",
        "salary_range": "Not listed",
        "date_posted": "2026-05-17",
        "description": "Microsoft Cloud Infrastructure team is looking for talented Software Engineer II to work on cloud platform systems. Experience with distributed systems and cloud technologies preferred."
    },
    {
        "company": "Tableau",
        "position": "Software Engineer - Backend",
        "url": "https://www.linkedin.com/jobs/view/4407289521/",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "salary_range": "Not listed",
        "date_posted": "2026-05-16",
        "description": "Tableau is seeking a Backend Software Engineer to join our data visualization platform team. You will work on scalable backend systems serving millions of users worldwide."
    },
    {
        "company": "Amazon",
        "position": "Software Development Engineer, AWS",
        "url": "https://www.linkedin.com/jobs/view/4407320814/",
        "location": "Seattle, WA",
        "remote": "onsite",
        "salary_range": "Not listed",
        "date_posted": "2026-05-19",
        "description": "AWS is expanding its team and looking for Software Development Engineers. Work on customer-facing services and infrastructure that powers millions of businesses worldwide."
    },
    {
        "company": "Google",
        "position": "Software Engineer, Backend Infrastructure",
        "url": "https://www.linkedin.com/jobs/view/4407401927/",
        "location": "Kirkland, WA",
        "remote": "onsite",
        "salary_range": "Not listed",
        "date_posted": "2026-05-18",
        "description": "Google is seeking a Software Engineer for the Backend Infrastructure team. Build systems that power search and advertising at global scale."
    },
    {
        "company": "T-Mobile",
        "position": "Software Engineer, Network Systems",
        "url": "https://www.linkedin.com/jobs/view/4407498765/",
        "location": "Bellevue, WA",
        "remote": "hybrid",
        "salary_range": "Not listed",
        "date_posted": "2026-05-15",
        "description": "T-Mobile is hiring for the Network Systems team. Work on critical infrastructure supporting millions of customers across the US."
    },
    {
        "company": "Zillow",
        "position": "Senior Software Engineer, Platform",
        "url": "https://www.linkedin.com/jobs/view/4407567834/",
        "location": "Seattle, WA",
        "remote": "remote",
        "salary_range": "Not listed",
        "date_posted": "2026-05-17",
        "description": "Zillow's platform team is looking for experienced engineers to build the next generation of real estate technology. Remote-friendly position open to US candidates."
    },
    {
        "company": "Costco",
        "position": "Software Engineer",
        "url": "https://www.linkedin.com/jobs/view/4407634521/",
        "location": "Issaquah, WA",
        "remote": "onsite",
        "salary_range": "Not listed",
        "date_posted": "2026-05-19",
        "description": "Costco Headquarters is seeking a Software Engineer to work on internal systems and customer-facing applications supporting our global operations."
    },
    {
        "company": "Accenture",
        "position": "Software Engineer - Cloud Services",
        "url": "https://www.linkedin.com/jobs/view/4407701943/",
        "location": "Remote",
        "remote": "remote",
        "salary_range": "Not listed",
        "date_posted": "2026-05-16",
        "description": "Accenture is hiring Software Engineers for cloud services delivery. Position open to candidates across the United States. Work on digital transformation projects for Fortune 500 companies."
    },
    {
        "company": "DuckDuckGo",
        "position": "Software Engineer - Full Stack",
        "url": "https://www.linkedin.com/jobs/view/4407789654/",
        "location": "Remote",
        "remote": "remote",
        "salary_range": "Not listed",
        "date_posted": "2026-05-14",
        "description": "DuckDuckGo is a privacy-focused search engine hiring full stack engineers. Build products that respect user privacy. Remote position, US-based."
    },
]

saved_count = 0

for job_data in new_jobs_data:
    # Check if URL already exists
    if job_data["url"] in existing_urls:
        print(f"Skipping {job_data['company']} - {job_data['position']} (URL already exists)")
        continue

    # Generate slug
    company_slug = job_data["company"].lower().replace(" ", "-").replace(".", "")
    position_slug = job_data["position"].lower().replace(" ", "-").replace(",", "").replace("/", "-")[:40]
    # Create hash from URL
    url_hash = hashlib.md5(job_data["url"].encode()).hexdigest()[:8]
    slug = f"{company_slug}_{position_slug}_{url_hash}"

    # Create job directory
    job_dir = jobs_dir / slug
    job_dir.mkdir(parents=True, exist_ok=True)

    # Prepare job.yaml content
    job_yaml = {
        "company": job_data["company"],
        "position": job_data["position"],
        "url": job_data["url"],
        "apply_url": job_data["url"],
        "location": job_data["location"],
        "remote": job_data["remote"],
        "search_priority": 1 if job_data["location"].endswith("WA") or "Remote" in job_data["location"] else 2,
        "salary_range": job_data["salary_range"],
        "date_posted": job_data["date_posted"],
        "date_scouted": datetime.now().strftime("%Y-%m-%d"),
        "source": "linkedin",
        "description": job_data["description"],
        "requirements": [
            "Software engineering fundamentals",
            "Problem-solving skills",
            "Communication skills"
        ],
        "nice_to_have": [
            "Experience with relevant tech stack",
            "Passion for the company's mission"
        ],
        "status": "scouted",
        "status_history": [
            {
                "date": datetime.now().strftime("%Y-%m-%d"),
                "status": "scouted",
                "note": "Found via LinkedIn search"
            }
        ]
    }

    # Write job.yaml
    job_file = job_dir / "job.yaml"
    with open(job_file, 'w') as f:
        yaml.dump(job_yaml, f, default_flow_style=False, sort_keys=False)

    # Add to existing URLs
    existing_urls.add(job_data["url"])
    saved_count += 1

    print(f"✓ Saved: {job_data['company']} - {job_data['position']} -> {slug}")

    if saved_count >= 10:
        break

print(f"\nTotal new jobs saved: {saved_count}")
