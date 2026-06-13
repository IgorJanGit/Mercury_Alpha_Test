#!/usr/bin/env python3
import json
import os
import hashlib
from datetime import datetime
from pathlib import Path
import re

def slugify(text):
    """Convert text to slug format"""
    text = text.lower().strip()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[-\s]+', '-', text)
    return text

def generate_slug(company, position, job_id):
    """Generate slug with 8-char hash"""
    combined = f"{company}_{position}_{job_id}"
    hash_obj = hashlib.md5(combined.encode())
    hash_str = hash_obj.hexdigest()[:8]
    company_slug = slugify(company)
    position_slug = slugify(position)
    return f"{company_slug}_{position_slug}_{hash_str}"

def create_job_file(job_data, output_dir):
    """Create a job.yaml file for a job"""
    slug = generate_slug(job_data['company'], job_data['position'], job_data['job_id'])
    job_dir = os.path.join(output_dir, slug)
    os.makedirs(job_dir, exist_ok=True)

    url = f"https://www.linkedin.com/jobs/view/{job_data['job_id']}/"

    job_yaml = f"""company: "{job_data['company']}"
position: "{job_data['position']}"
url: "{url}"
apply_url: "{url}"
location: "{job_data['location']}"
remote: "{job_data['remote']}"
search_priority: 1
salary_range: "Not listed"
date_posted: "{job_data['date_posted']}"
date_scouted: "{datetime.now().strftime('%Y-%m-%d')}"
source: "linkedin"
description: |
  Job description to be filled in manually.
requirements: []
nice_to_have: []
status: "scouted"
status_history:
  - date: "{datetime.now().strftime('%Y-%m-%d')}"
    status: "scouted"
    note: "Found via LinkedIn search in Seattle, WA and remote"
"""

    job_file = os.path.join(job_dir, 'job.yaml')
    with open(job_file, 'w') as f:
        f.write(job_yaml)

    print(f"Created: {job_file}")
    return slug, url

# Load jobs from JSON
with open('/tmp/jobs_to_add.json', 'r') as f:
    jobs = json.load(f)

output_dir = '/home/igorj/KeySmash/Mercury_Alpha_Test/data/jobs'
created_slugs = []

for job in jobs:
    slug, url = create_job_file(job, output_dir)
    created_slugs.append({'slug': slug, 'url': url})

print(f"\nCreated {len(created_slugs)} job files:")
for item in created_slugs:
    print(f"  {item['slug']}")
