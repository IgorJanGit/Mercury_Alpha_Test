#!/usr/bin/env python3
import os
import yaml
from datetime import datetime
import hashlib

# Job data from LinkedIn search results
jobs_to_save = [
    {
        "company": "Atoms",
        "position": "Software Engineer - New Grad",
        "location": "Seattle, WA",
        "remote": "onsite",
        "url": "https://www.linkedin.com/jobs/view/4409947975/",
        "salary_range": "$70.00 per hour",
        "date_posted": "2026-05-06",  # 1 day ago
        "description": """Atoms is building the machines that power the next era of progress. Over the last decade, software has transformed the digital world. But the physical world, where food is made, minerals are mined, goods are moved, and industries are run, remains far less intelligent, far less efficient, and far more constrained. We're changing that.

Atoms builds Physical AI— real-world robots for the industries that move civilization forward, starting with food, mining, and transport. Our systems are designed to understand, predict, and control the real world with precision, turning complex physical operations into something more reliable, more scalable, and more productive.

This work requires more than robotics. It requires deep integration across hardware, software, AI, operations, manufacturing, and real estate. We don't just build machines in a lab. We deploy them into real environments, operate them, learn from them, and improve them until they work at scale.

We are roboticists, engineers, operators, and builders. We believe the next great technology companies will not only transform information, but the physical systems that shape everyday life.

If you want to work on hard problems with real-world impact, join us.

ROLE:
As an Engineer, you'll design, implement, and optimize systems that power mission-critical applications. Your role will adapt to your strengths and interests, with opportunities to focus on:
- Infrastructure: Build and maintain scalable, secure, and high-performance systems to ensure operational reliability.
- Platform: Develop robust APIs and developer tools to improve team efficiency and scalability.
- Product: Engineer backend services that support customer-facing applications and deliver seamless user experiences.

CORE RESPONSIBILITIES:
- Architect and implement scalable backend systems and APIs.
- Ensure high system performance, reliability, and security.
- Collaborate with product managers, designers, and other engineers to deliver end-to-end solutions.
- Participate in code reviews, testing, and documentation to maintain high-quality standards.
- Mentor junior engineers or take on leadership roles, depending on your seniority.

WHAT WE'RE LOOKING FOR:
We value diversity of experience and are looking for individuals passionate about solving complex problems.

BASIC QUALIFICATIONS:
- Proficiency in backend programming languages like Java or Go.
- Familiarity with relational and/or NoSQL databases (e.g., PostgreSQL, MongoDB, Redis).
- Experience with cloud platforms like AWS, Google Cloud, or Azure.
- Understanding of RESTful APIs, microservices, and distributed systems.
- Strong debugging and problem-solving skills.

PREFERRED QUALIFICATIONS:
- Graduating in Winter/Spring or Summer 2026
- Experience with containerization technologies like Docker and Kubernetes.
- Knowledge of CI/CD pipelines and DevOps practices.
- Exposure to large-scale data processing or event-driven architectures.
- Prior industry experience via internships, co-ops, or other.

WHY JOIN US:
At Atoms, you'll work on one of the defining challenges of our time—bringing automation into the physical world to drive real, lasting impact. We exist to uncover valuable unknown truths and turn them into progress, which means constantly pushing beyond what's known and building what doesn't yet exist. The work is ambitious and often challenging, but it's grounded in a shared sense of purpose and a team committed to seeing it through together. Our work only matters if it serves others, and we know that meaningful progress depends on the trust of the people we serve and the strength of our team—so we invest in both, creating an environment where you can do your best work and grow.

WHAT ELSE YOU NEED TO KNOW:
This role is based in our Seattle office. Atoms is a company driven by invention and continuous change - we are constantly reimagining our industries, building new products, and refining how we operate. We do our best work together. That's why all of our office-based teams work onsite, five days a week.""",
        "requirements": [
            "Proficiency in backend programming languages like Java or Go",
            "Familiarity with relational and/or NoSQL databases (PostgreSQL, MongoDB, Redis)",
            "Experience with cloud platforms like AWS, Google Cloud, or Azure",
            "Understanding of RESTful APIs, microservices, and distributed systems",
            "Strong debugging and problem-solving skills"
        ],
        "nice_to_have": [
            "Graduating in Winter/Spring or Summer 2026",
            "Experience with containerization technologies like Docker and Kubernetes",
            "Knowledge of CI/CD pipelines and DevOps practices",
            "Exposure to large-scale data processing or event-driven architectures",
            "Prior industry experience via internships, co-ops, or other"
        ]
    },
    {
        "company": "SpaceX",
        "position": "Satellite Systems Software Engineer (Starlink)",
        "location": "Redmond, WA",
        "remote": "onsite",
        "url": "https://www.linkedin.com/jobs/view/4367339013/",
        "salary_range": "Not listed",
        "date_posted": "Unknown",
        "description": "Satellite Systems Software Engineer (Starlink) position with verification.",
        "requirements": [],
        "nice_to_have": []
    },
    {
        "company": "Tata Consultancy Services",
        "position": "Engineer",
        "location": "Seattle, WA",
        "remote": "onsite",
        "url": "https://www.linkedin.com/jobs/view/4407085270/",
        "salary_range": "Not listed",
        "date_posted": "Unknown",
        "description": "Engineer position with verification.",
        "requirements": [],
        "nice_to_have": []
    },
    {
        "company": "Actalent",
        "position": "Python Test Engineer",
        "location": "Kirkland, WA",
        "remote": "onsite",
        "url": "https://www.linkedin.com/jobs/view/4409151785/",
        "salary_range": "Not listed",
        "date_posted": "Unknown",
        "description": "Python Test Engineer position with verification.",
        "requirements": [],
        "nice_to_have": []
    },
    {
        "company": "Epic",
        "position": "Entry-Level Technical Solutions Engineer",
        "location": "Seattle, WA",
        "remote": "onsite",
        "url": "https://www.linkedin.com/jobs/view/4377658058/",
        "salary_range": "Not listed",
        "date_posted": "Unknown",
        "description": "Entry-Level Technical Solutions Engineer position with verification.",
        "requirements": [],
        "nice_to_have": []
    },
    {
        "company": "Blue Origin",
        "position": "Software Engineer II - ACE",
        "location": "Greater Seattle Area, WA",
        "remote": "onsite",
        "url": "https://www.linkedin.com/jobs/view/4384408141/",
        "salary_range": "Not listed",
        "date_posted": "Unknown",
        "description": "Software Engineer II - ACE position with verification. 401(k) benefit.",
        "requirements": [],
        "nice_to_have": []
    },
    {
        "company": "Finpilot",
        "position": "Software Engineer",
        "location": "Seattle, WA",
        "remote": "onsite",
        "url": "https://www.linkedin.com/jobs/view/4402754670/",
        "salary_range": "Not listed",
        "date_posted": "Unknown",
        "description": "Software Engineer position. Actively reviewing applicants. Easy Apply available.",
        "requirements": [],
        "nice_to_have": []
    },
    {
        "company": "INRIX",
        "position": "Software Development Engineer",
        "location": "Bellevue, WA",
        "remote": "hybrid",
        "url": "https://www.linkedin.com/jobs/view/4402559065/",
        "salary_range": "Not listed",
        "date_posted": "Unknown",
        "description": "Software Development Engineer position with verification. 401(k) benefit.",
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
