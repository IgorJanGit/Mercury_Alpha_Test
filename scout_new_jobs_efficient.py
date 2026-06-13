#!/usr/bin/env python3
"""
Efficient job scouting script to find and save new Software Engineer jobs.
Focus on finding exactly 10 new jobs from LinkedIn and Indeed.
"""

import json
import os
import sys
import hashlib
import yaml
from datetime import datetime
from pathlib import Path
import time

# Job data structure
class JobScout:
    def __init__(self):
        self.jobs_dir = Path("/home/igorj/KeySmash/Mercury_Alpha_Test/data/jobs")
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.existing_jobs = self._load_existing_jobs()
        self.new_jobs = []

    def _load_existing_jobs(self):
        """Load all existing job URLs to check for duplicates."""
        existing_urls = set()
        for job_dir in self.jobs_dir.glob("*/"):
            job_yaml = job_dir / "job.yaml"
            if job_yaml.exists():
                with open(job_yaml, 'r') as f:
                    try:
                        job_data = yaml.safe_load(f)
                        if job_data and 'url' in job_data:
                            existing_urls.add(job_data['url'])
                    except Exception as e:
                        print(f"Error reading {job_yaml}: {e}")
        return existing_urls

    def _generate_slug(self, company, position):
        """Generate a slug for the job directory."""
        # Clean company and position names
        company_clean = company.lower().replace(" ", "-").replace("&", "and")[:30]
        position_clean = position.lower().replace(" ", "-").replace("&", "and")[:50]
        # Add hash to ensure uniqueness
        unique_str = f"{company}{position}{time.time()}".encode()
        hash_suffix = hashlib.md5(unique_str).hexdigest()[:8]
        return f"{company_clean}_{position_clean}_{hash_suffix}"

    def save_job(self, company, position, url, location, remote, salary, description, requirements, nice_to_have, source):
        """Save a job to the data/jobs directory."""
        if url in self.existing_jobs:
            print(f"  [SKIP] Already scouted: {position} at {company}")
            return False

        slug = self._generate_slug(company, position)
        job_dir = self.jobs_dir / slug
        job_dir.mkdir(parents=True, exist_ok=True)

        job_yaml = job_dir / "job.yaml"

        job_data = {
            'company': company,
            'position': position,
            'url': url,
            'apply_url': url,
            'location': location,
            'remote': remote,
            'search_priority': 1 if 'WA' in location or remote == 'remote' else 2,
            'salary_range': salary if salary else 'Not listed',
            'date_posted': 'Unknown',
            'date_scouted': datetime.now().strftime('%Y-%m-%d'),
            'source': source,
            'description': description,
            'requirements': requirements if requirements else [],
            'nice_to_have': nice_to_have if nice_to_have else [],
            'status': 'scouted',
            'status_history': [
                {
                    'date': datetime.now().strftime('%Y-%m-%d'),
                    'status': 'scouted',
                    'note': f'Found via {source} search'
                }
            ]
        }

        with open(job_yaml, 'w') as f:
            yaml.dump(job_data, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

        self.existing_jobs.add(url)
        self.new_jobs.append((company, position, location, slug))
        print(f"  [SAVED] {position} at {company} ({location})")
        return True

# Manual job entries based on what we found on LinkedIn
if __name__ == "__main__":
    scout = JobScout()

    # Jobs found from Software Developer search in Seattle, WA (page 3)
    jobs_to_save = [
        {
            'company': 'Reddit, Inc.',
            'position': 'Frontend Engineer, Ads Growth',
            'url': 'https://www.linkedin.com/jobs/view/4424287530/',
            'location': 'United States (Remote)',
            'remote': 'remote',
            'salary': 'Not listed',
            'source': 'linkedin',
            'description': 'Reddit is seeking a Frontend Engineer to join the Advertiser Growth Activation team. Build performant, mobile-optimized ad growth experiences on ads.reddit.com and partner platforms.',
            'requirements': ['3+ years frontend engineering', 'TypeScript and JavaScript proficiency', 'Strong software engineering fundamentals', 'Experience building responsive web applications', 'Ramp quickly in new codebases'],
            'nice_to_have': ['Ad tech experience', 'Consumer-facing site experience', 'A/B testing experience', 'AI/data-driven product interest']
        },
        {
            'company': 'SNF AI',
            'position': 'Software Engineer – Integrations & Automation',
            'url': 'https://www.linkedin.com/jobs/view/4420735470/',
            'location': 'United States (Remote)',
            'remote': 'remote',
            'salary': 'Not listed',
            'source': 'linkedin',
            'description': 'SNF AI is looking for a Software Engineer to build integrations and automation solutions.',
            'requirements': [],
            'nice_to_have': []
        },
        {
            'company': 'CBTS',
            'position': 'Full Stack Software Engineer',
            'url': 'https://www.linkedin.com/jobs/view/4424431779/',
            'location': 'United States (Remote)',
            'remote': 'remote',
            'salary': 'Not listed',
            'source': 'linkedin',
            'description': 'Full Stack Software Engineer position available as W2 Contract. No 3rd party contractors.',
            'requirements': [],
            'nice_to_have': []
        },
        {
            'company': 'Stelvio Inc.',
            'position': 'Full Stack Engineer',
            'url': 'https://www.linkedin.com/jobs/view/4423396909/',
            'location': 'United States (Remote)',
            'remote': 'remote',
            'salary': 'Not listed',
            'source': 'linkedin',
            'description': 'Full Stack Engineer position at Stelvio Inc., a remote-first company.',
            'requirements': [],
            'nice_to_have': []
        },
        {
            'company': 'Ascendion',
            'position': 'C# Developer',
            'url': 'https://www.linkedin.com/jobs/view/4424235749/',
            'location': 'United States (Remote)',
            'remote': 'remote',
            'salary': '$90K/yr - $110K/yr',
            'source': 'linkedin',
            'description': 'C# Developer position with competitive salary and benefits.',
            'requirements': ['C# expertise', 'Software development skills'],
            'nice_to_have': ['401(k)', 'Medical', 'Vision', 'Dental']
        },
        {
            'company': 'Lorven Technologies Inc.',
            'position': '.NET Developer/Facets',
            'url': 'https://www.linkedin.com/jobs/view/4424427373/',
            'location': 'Mountlake Terrace, WA (Hybrid)',
            'remote': 'hybrid',
            'salary': 'Not listed',
            'source': 'linkedin',
            'description': '.NET Developer/Facets position in the Seattle area.',
            'requirements': ['.NET experience', 'Facets knowledge'],
            'nice_to_have': []
        },
        {
            'company': 'Precision Technologies',
            'position': 'Frontend Developer',
            'url': 'https://www.linkedin.com/jobs/view/4424400850/',
            'location': 'United States (Remote)',
            'remote': 'remote',
            'salary': 'Not listed',
            'source': 'linkedin',
            'description': 'Frontend Developer opportunity with Precision Technologies.',
            'requirements': ['Frontend development experience'],
            'nice_to_have': []
        },
        {
            'company': 'Alignerr',
            'position': 'Software Engineer - Backend',
            'url': 'https://www.linkedin.com/jobs/view/4422669099/',
            'location': 'Seattle, WA (Remote)',
            'remote': 'remote',
            'salary': '$90/hr - $120/hr',
            'source': 'linkedin',
            'description': 'Backend Software Engineer position at Alignerr focusing on backend systems.',
            'requirements': ['Backend development', 'System design'],
            'nice_to_have': []
        },
        {
            'company': 'Fieldguide',
            'position': 'Software Engineer, Production Support',
            'url': 'https://www.linkedin.com/jobs/view/4421248013/',
            'location': 'United States (Remote)',
            'remote': 'remote',
            'salary': '$150K/yr - $180K/yr',
            'source': 'linkedin',
            'description': 'Software Engineer focused on production support at Fieldguide.',
            'requirements': ['Production support experience', 'Software engineering'],
            'nice_to_have': []
        },
        {
            'company': 'micro1',
            'position': 'Software Engineer, New Grad (Zara)',
            'url': 'https://www.linkedin.com/jobs/view/4422811285/',
            'location': 'Remote',
            'remote': 'remote',
            'salary': 'Not listed',
            'source': 'linkedin',
            'description': 'Early-career fullstack role designed for recent graduates. Build real products with Zara AI Recruiter.',
            'requirements': ['Recent graduate in CS or related field', 'JavaScript/TypeScript', 'React experience', 'Node.js familiarity', 'Database knowledge'],
            'nice_to_have': ['Internship experience', 'Cloud platform exposure', 'Git and CI/CD basics', 'AI interest']
        }
    ]

    print("\n=== Job Scouting ===\n")
    print(f"Existing jobs: {len(scout.existing_jobs)}")
    print("Saving new jobs...\n")

    saved_count = 0
    for job in jobs_to_save:
        if scout.save_job(
            job['company'],
            job['position'],
            job['url'],
            job['location'],
            job['remote'],
            job['salary'],
            job['description'],
            job['requirements'],
            job['nice_to_have'],
            job['source']
        ):
            saved_count += 1
            if saved_count >= 10:
                break

    print(f"\n=== Results ===")
    print(f"Saved {saved_count} new jobs")
    if scout.new_jobs:
        print("\nNew jobs saved:")
        for company, position, location, slug in scout.new_jobs:
            print(f"  - {position} at {company} ({location})")
            print(f"    Path: data/jobs/{slug}/")
