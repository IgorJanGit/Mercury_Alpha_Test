#!/usr/bin/env python3
import os
import yaml
from datetime import datetime
import hashlib

# Two additional jobs
jobs_to_save = [
    {
        "company": "DocuSign",
        "position": "Software Engineer",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "url": "https://www.linkedin.com/jobs/view/4404250941/",
        "salary_range": "Not listed",
        "date_posted": "Unknown",
        "description": "Software Engineer position at DocuSign in Seattle, WA. Hybrid work arrangement.",
        "requirements": [],
        "nice_to_have": []
    },
    {
        "company": "iSpot",
        "position": "Software Development Engineer 1",
        "location": "Bellevue, WA",
        "remote": "hybrid",
        "url": "https://www.linkedin.com/jobs/view/4401485983/",
        "salary_range": "Not listed",
        "date_posted": "2026-04-23",  # 2 weeks ago
        "description": "Software Development Engineer 1 position at iSpot. Hybrid work arrangement in Bellevue, WA.",
        "requirements": [],
        "nice_to_have": []
    }
]

def generate_slug(company, position):
    """Generate a URL-safe slug from company and position"""
    base = f"{company}_{position}".lower().replace(" ", "-").replace(",", "").replace(".", "")
    hash_suffix = hashlib.md5(f"{company}{position}".encode()).hexdigest()[:8]
    return f"{base}_{hash_suffix}"

def save_job(job_data):
    """Save a job to the jobs directory"""
    slug = generate_slug(job_data["company"], job_data["position"])
    job_dir = f"/home/igorj/KeySmash/Mercury_Alpha_Test/data/jobs/{slug}"
    os.makedirs(job_dir, exist_ok=True)

    job_yaml = {
        "company": job_data["company"],
        "position": job_data["position"],
        "url": job_data["url"],
        "apply_url": job_data["url"],
        "location": job_data["location"],
        "remote": job_data["remote"],
        "search_priority": 1,
        "salary_range": job_data["salary_range"],
        "date_posted": job_data["date_posted"],
        "date_scouted": "2026-05-07",
        "source": "linkedin",
        "description": job_data["description"],
        "requirements": job_data["requirements"],
        "nice_to_have": job_data["nice_to_have"],
        "status": "scouted",
        "status_history": [
            {
                "date": "2026-05-07",
                "status": "scouted",
                "note": "Found via LinkedIn search"
            }
        ]
    }

    job_yaml_path = os.path.join(job_dir, "job.yaml")
    with open(job_yaml_path, "w") as f:
        yaml.dump(job_yaml, f, default_flow_style=False, sort_keys=False)

    return slug, job_dir

# Save all jobs
saved_jobs = []
for job in jobs_to_save:
    slug, job_dir = save_job(job)
    saved_jobs.append({
        "company": job["company"],
        "position": job["position"],
        "location": job["location"],
        "slug": slug
    })
    print(f"Saved: {job['company']} - {job['position']} ({job['location']})")

print(f"\nTotal saved: {len(saved_jobs)} jobs")
