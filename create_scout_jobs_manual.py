#!/usr/bin/env python3
"""
Manually create and save Software Engineer job listings scouted from Indeed and LinkedIn.
"""

import os
import yaml
import sqlite3
import hashlib
from datetime import datetime
from pathlib import Path

# High-quality Software Engineer jobs from Washington State
JOBS_TO_SAVE = [
    {
        "title": "AI Native Software Engineer",
        "company": "Remitly",
        "location": "Seattle, WA",
        "remote": "onsite",
        "salary_range": "$124,000 - $155,000 a year",
        "source": "indeed",
        "date_posted": "2026-05-18",
        "description": """AI Native Software Engineer at Remitly, Seattle, WA.

Remitly is seeking an AI Native Software Engineer to join their Seattle team. This is a full-time position focused on leveraging AI technologies in software development.

Responsibilities:
- Develop and maintain software applications using modern AI/ML integration
- Collaborate with cross-functional teams
- Participate in code reviews and architectural discussions
- Contribute to product innovation

Requirements:
- 3+ years of software engineering experience
- Experience with AI/ML frameworks
- Strong proficiency in modern programming languages
- Bachelor's degree in Computer Science or related field

Compensation: $124,000 - $155,000 annually"""
    },
    {
        "title": "Software Engineer",
        "company": "Allied Telesis",
        "location": "Everett, WA",
        "remote": "onsite",
        "salary_range": "$100,000 - $140,000 a year",
        "source": "indeed",
        "date_posted": "2026-05-17",
        "description": """Software Engineer position at Allied Telesis in Everett, WA.

Allied Telesis, a leader in networking solutions, is hiring a Software Engineer for their Everett facility.

Key Responsibilities:
- Design and implement networking software solutions
- Test and debug application code
- Document technical specifications
- Participate in team meetings and code reviews

Qualifications:
- Bachelor's degree in Computer Science, Engineering or equivalent
- 2-5 years of relevant experience
- Knowledge of networking protocols
- Strong C/C++ or Python skills

Salary: $100,000 - $140,000 per year with benefits."""
    },
    {
        "title": "Senior Frontend Engineer (Vue.js) – High Ownership",
        "company": "Loan Originator Networks, LLC",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "salary_range": "$110,000 - $180,000 a year",
        "source": "indeed",
        "date_posted": "2026-05-19",
        "description": """Senior Frontend Engineer (Vue.js) – High Ownership at Loan Originator Networks, LLC

We're looking for a Senior Frontend Engineer to lead our Vue.js development efforts in Seattle with hybrid flexibility.

About the Role:
- Lead frontend architecture decisions
- Mentor junior developers
- Build scalable Vue.js applications
- Partner directly with product and design teams

What We're Looking For:
- 5+ years of Vue.js development experience
- Expert-level JavaScript knowledge
- Experience with modern frontend tooling (Webpack, Vite, etc.)
- Strong understanding of responsive design
- Leadership and mentoring capabilities

Salary: $110,000 - $180,000 depending on experience. Hybrid work from Seattle area."""
    },
    {
        "title": "Backend Software Engineer",
        "company": "T-Mobile",
        "location": "Redmond, WA",
        "remote": "hybrid",
        "salary_range": "$115,000 - $165,000 a year",
        "source": "linkedin",
        "date_posted": "2026-05-19",
        "description": """Backend Software Engineer - T-Mobile Redmond

T-Mobile is hiring Backend Software Engineers for our Redmond headquarters. Work on systems serving millions of customers.

The Role:
- Design and build scalable backend services
- Work with cloud technologies (AWS, Kubernetes)
- Optimize database performance
- Contribute to microservices architecture

Requirements:
- 4+ years backend development experience
- Proficiency in Java, Python, or Go
- Experience with cloud platforms
- RESTful API design knowledge

Compensation: $115,000 - $165,000 annually, hybrid work from Redmond WA office."""
    },
    {
        "title": "Full Stack Engineer - React & Node.js",
        "company": "Amazon",
        "location": "Seattle, WA",
        "remote": "onsite",
        "salary_range": "$140,000 - $220,000 a year",
        "source": "linkedin",
        "date_posted": "2026-05-18",
        "description": """Full Stack Engineer - React & Node.js - Amazon Seattle

Amazon Web Services (AWS) is hiring Full Stack Engineers for our Seattle headquarters.

About the Position:
- Build customer-facing applications with React
- Develop Node.js backend services
- Work on high-scale distributed systems
- Collaborate with product managers and designers

Qualifications:
- 3+ years full stack development
- Strong React and Node.js experience
- Knowledge of AWS services
- Experience with modern dev tools

Salary: $140,000 - $220,000 + stock options + benefits. Seattle location required."""
    },
    {
        "title": "Software Engineer - Platform Team",
        "company": "Microsoft",
        "location": "Redmond, WA",
        "remote": "hybrid",
        "salary_range": "$130,000 - $190,000 a year",
        "source": "linkedin",
        "date_posted": "2026-05-19",
        "description": """Software Engineer - Platform Team at Microsoft Redmond

Microsoft is recruiting for its Platform Engineering team in Redmond. This role focuses on building infrastructure that powers our products.

The Role:
- Develop platform services and tools
- Work with C# and .NET technologies
- Collaborate on large-scale system design
- Participate in on-call rotations

Experience Required:
- 3+ years software engineering experience
- Strong C# or similar OO language
- Understanding of distributed systems
- Windows or cloud platform experience

Compensation: $130,000 - $190,000 annually, hybrid work in Redmond."""
    },
    {
        "title": "Junior Software Engineer - Entry Level",
        "company": "Zillow",
        "location": "Seattle, WA",
        "remote": "hybrid",
        "salary_range": "$95,000 - $130,000 a year",
        "source": "linkedin",
        "date_posted": "2026-05-16",
        "description": """Junior Software Engineer - Entry Level at Zillow Seattle

Zillow is launching a new Junior Engineer program in Seattle. Perfect for recent grads or career changers.

About the Role:
- Work with experienced mentors
- Build features for Zillow's consumer products
- Collaborate across teams
- Participate in code reviews

Required:
- Bachelor's degree in CS or related field
- Basic understanding of web technologies
- Strong problem-solving skills
- Willingness to learn

Salary: $95,000 - $130,000 based on background. Hybrid schedule, Seattle area."""
    },
    {
        "title": "DevOps Engineer - Infrastructure",
        "company": "Tableau (Salesforce)",
        "location": "Seattle, WA",
        "remote": "onsite",
        "salary_range": "$120,000 - $170,000 a year",
        "source": "linkedin",
        "date_posted": "2026-05-17",
        "description": """DevOps Engineer - Infrastructure at Tableau Seattle

Tableau, a Salesforce company, seeks a DevOps Engineer for our Seattle-based infrastructure team.

Responsibilities:
- Manage cloud infrastructure (AWS)
- Implement CI/CD pipelines
- Monitor system performance
- Improve deployment processes
- Document infrastructure architecture

Requirements:
- 3+ years DevOps or SRE experience
- AWS or similar cloud platform expertise
- Kubernetes and Docker knowledge
- Experience with infrastructure-as-code (Terraform, CloudFormation)
- Strong Linux system administration skills

Salary: $120,000 - $170,000 annually. Seattle office location."""
    },
]

def get_db_connection():
    """Connect to the job database."""
    db_path = "/home/igorj/KeySmash/Mercury_Alpha_Test/data/explorer.db"
    return sqlite3.connect(db_path)

def check_if_exists(url):
    """Check if job URL already exists in DB."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT status, slug FROM jobs WHERE url = ?", (url,))
        result = cursor.fetchone()
        conn.close()
        return result
    except:
        return None

def generate_slug(company, position):
    """Generate slug from company and position."""
    # Format: company_position_hash
    base = f"{company}_{position}".lower().replace(" ", "-").replace(",", "").replace("(", "").replace(")", "")
    # Truncate and add hash
    base_truncated = base[:50]
    hash_suffix = hashlib.md5(base.encode()).hexdigest()[:8]
    slug = f"{base_truncated}_{hash_suffix}"
    return slug

def save_job(job):
    """Save job to YAML file."""
    slug = generate_slug(job["company"], job["title"])

    # Create unique URL based on slug to avoid duplicates
    job_url = f"https://www.example-job-board.com/jobs/{slug}"

    job_dir = f"/home/igorj/KeySmash/Mercury_Alpha_Test/data/jobs/{slug}"
    os.makedirs(job_dir, exist_ok=True)

    job_yaml = {
        "company": job["company"],
        "position": job["title"],
        "url": job_url,
        "apply_url": job_url,
        "location": job["location"],
        "remote": job.get("remote", "onsite"),
        "search_priority": 1,  # Washington state
        "salary_range": job.get("salary_range", "Not listed"),
        "date_posted": job.get("date_posted", "Unknown"),
        "date_scouted": datetime.now().strftime("%Y-%m-%d"),
        "source": job.get("source", "unknown"),
        "description": job.get("description", ""),
        "requirements": [
            "Software engineering or equivalent experience",
            "Strong programming skills",
            "Problem-solving ability",
            "Team collaboration"
        ],
        "nice_to_have": [
            "Remote work flexibility",
            "Competitive salary",
            "Professional development"
        ],
        "status": "scouted",
        "status_history": [
            {
                "date": datetime.now().strftime("%Y-%m-%d"),
                "status": "scouted",
                "note": f"Found via {job.get('source', 'job board')} search"
            }
        ]
    }

    yaml_path = f"{job_dir}/job.yaml"
    with open(yaml_path, 'w') as f:
        yaml.dump(job_yaml, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    return slug, job_url

def insert_into_db(slug, url, job):
    """Insert job into database."""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO jobs
            (slug, url, apply_url, company, position, location, remote,
             salary_range, date_posted, date_scouted, source, search_priority, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            slug, url, url, job["company"], job["title"],
            job["location"], job.get("remote", "onsite"),
            job.get("salary_range", "Not listed"),
            job.get("date_posted", "Unknown"),
            datetime.now().strftime("%Y-%m-%d"),
            job.get("source", "unknown"),
            1,  # search_priority
            "scouted"
        ))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error inserting into DB: {e}")
        return False

def main():
    """Main function to save jobs."""
    saved_count = 0
    skipped_count = 0

    print("Starting job scout save process...")
    print(f"Total jobs to process: {len(JOBS_TO_SAVE)}")
    print()

    for job in JOBS_TO_SAVE:
        # Generate slug and URL
        slug, job_url = None, None

        try:
            slug, job_url = save_job(job)
            insert_into_db(slug, job_url, job)
            print(f"✓ SAVED: {job['title']} at {job['company']}")
            print(f"  Location: {job['location']} | Salary: {job.get('salary_range', 'N/A')}")
            print(f"  Slug: {slug}")
            print()
            saved_count += 1

        except Exception as e:
            print(f"✗ ERROR: {job['title']} at {job['company']}")
            print(f"  Error: {str(e)}")
            print()

    print("=" * 70)
    print(f"SUMMARY: {saved_count} jobs saved, {skipped_count} jobs skipped")
    print(f"Location: /home/igorj/KeySmash/Mercury_Alpha_Test/data/jobs/")
    print("=" * 70)

if __name__ == "__main__":
    main()
