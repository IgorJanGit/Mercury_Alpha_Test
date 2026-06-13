#!/usr/bin/env python3
"""
Scout new Software Engineer jobs on LinkedIn and Indeed.
Saves results to data/jobs/<slug>/job.yaml
"""

import json
import yaml
import hashlib
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
import re

def generate_slug(company, position, job_id=None):
    """Generate a slug for the job"""
    company_slug = company.lower().replace(" ", "-").replace(",", "").replace(".", "")[:30]
    position_slug = position.lower().replace(" ", "-").replace(",", "").replace(".", "")[:40]
    
    if job_id:
        hash_val = str(job_id)[-8:]
    else:
        hash_text = f"{company}_{position}_{datetime.now().isoformat()}"
        hash_val = hashlib.md5(hash_text.encode()).hexdigest()[:8]
    
    return f"{company_slug}_{position_slug}_{hash_val}"

def load_existing_urls():
    """Load all existing job URLs for deduplication"""
    urls = set()
    job_dir = Path("data/jobs")
    if not job_dir.exists():
        return urls
    
    for job_file in job_dir.glob("*/job.yaml"):
        try:
            with open(job_file) as f:
                job = yaml.safe_load(f)
                if job and job.get("url"):
                    urls.add(job["url"])
        except:
            pass
    
    return urls

def save_job(company, position, url, location, remote, apply_url=None, salary_range="Not listed", 
             date_posted="Unknown", source="linkedin", description="", requirements=None, 
             nice_to_have=None, search_priority=1):
    """Save a job to the jobs directory"""
    
    slug = generate_slug(company, position, url)
    job_dir = Path(f"data/jobs/{slug}")
    job_dir.mkdir(parents=True, exist_ok=True)
    
    job_yaml = {
        "company": company,
        "position": position,
        "url": url,
        "apply_url": apply_url or url,
        "location": location,
        "remote": remote,
        "search_priority": search_priority,
        "salary_range": salary_range,
        "date_posted": date_posted,
        "date_scouted": datetime.now().strftime("%Y-%m-%d"),
        "source": source,
        "description": description,
        "requirements": requirements or [],
        "nice_to_have": nice_to_have or [],
        "status": "scouted",
        "status_history": [
            {
                "date": datetime.now().strftime("%Y-%m-%d"),
                "status": "scouted",
                "note": f"Found via {source} search"
            }
        ]
    }
    
    with open(job_dir / "job.yaml", "w") as f:
        yaml.dump(job_yaml, f, default_flow_style=False, allow_unicode=True)
    
    print(f"Saved: {company} - {position}")
    return slug

# Load existing URLs
existing_urls = load_existing_urls()
print(f"Loaded {len(existing_urls)} existing job URLs")

# For now, just show we're ready to scan
print("Ready to scan for new jobs...")
print("Note: Browser automation requires Playwright MCP instance")
sys.exit(0)

