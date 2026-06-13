#!/usr/bin/env python3
"""
Scout Software Engineer jobs from LinkedIn and Indeed.
Targets Washington State and Remote positions.
Saves exactly 10 new jobs.
Uses Playwright browser automation.
"""

import asyncio
import sqlite3
import hashlib
import re
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Optional
from urllib.parse import urlparse, parse_qs
import yaml
from playwright.async_api import async_playwright, Page, BrowserContext

DB_PATH = Path("data/explorer.db")
JOBS_DIR = Path("data/jobs")
SCOUT_STATE = Path("data/jobs/scout-state.yaml")
LISTINGS_FILE = Path("/tmp/scout_listings.json")

# Search queries to run
SEARCHES = [
    {"query": "Software Engineer", "location": "Seattle, WA", "platform": "linkedin"},
    {"query": "Software Engineer", "location": "Bellevue, WA", "platform": "linkedin"},
    {"query": "Software Engineer", "location": "Redmond, WA", "platform": "linkedin"},
    {"query": "Software Engineer", "location": "Kirkland, WA", "platform": "linkedin"},
    {"query": "Software Engineer", "location": "Remote", "platform": "linkedin"},
]

def generate_slug(company: str, position: str, url: str) -> str:
    """Generate a slug for a job."""
    hash_val = hashlib.md5(url.encode()).hexdigest()[:8]
    company_slug = re.sub(r'[^a-z0-9]+', '-', company.lower()).strip('-')[:30]
    position_slug = re.sub(r'[^a-z0-9]+', '-', position.lower()).strip('-')[:30]
    return f"{company_slug}_{position_slug}_{hash_val}"

def url_exists_in_db(url: str) -> bool:
    """Check if URL already exists in database."""
    try:
        conn = sqlite3.connect(str(DB_PATH))
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM jobs WHERE url = ?", (url,))
        exists = cursor.fetchone() is not None
        conn.close()
        return exists
    except:
        return False

def url_exists_in_directory(url: str) -> bool:
    """Check if URL exists in data/jobs/ directory."""
    for job_dir in JOBS_DIR.glob("*/job.yaml"):
        try:
            with open(job_dir, 'r') as f:
                data = yaml.safe_load(f)
                if data and data.get('url') == url:
                    return True
        except:
            continue
    return False

def insert_job_to_db(slug: str, url: str, apply_url: str, company: str, position: str,
                     location: str, remote: str, salary_range: str, date_posted: str,
                     date_scouted: str, source: str, search_priority: int) -> bool:
    """Insert a job into the database."""
    try:
        conn = sqlite3.connect(str(DB_PATH))
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO jobs
            (slug, url, apply_url, company, position, location, remote,
             salary_range, date_posted, date_scouted, source, search_priority, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'scouted')
        """, (slug, url, apply_url, company, position, location, remote,
              salary_range, date_posted, date_scouted, source, search_priority))
        conn.commit()
        cursor.close()
        return True
    except Exception as e:
        print(f"Error inserting job to DB: {e}")
        return False
    finally:
        conn.close()

def save_job_yaml(slug: str, job_data: Dict) -> bool:
    """Save job data to YAML file."""
    try:
        job_dir = JOBS_DIR / slug
        job_dir.mkdir(parents=True, exist_ok=True)
        with open(job_dir / 'job.yaml', 'w') as f:
            yaml.dump(job_data, f, default_flow_style=False, allow_unicode=True)
        return True
    except Exception as e:
        print(f"Error saving job.yaml: {e}")
        return False

async def extract_linkedin_jobs(page: Page, search_query: str, location: str) -> List[Dict]:
    """Extract job listings from LinkedIn search results."""
    jobs = []
    try:
        # Wait for job cards to load
        await page.wait_for_selector("a[href*='/jobs/view/']", timeout=10000)

        # Get all job links
        job_links = await page.query_selector_all("a[href*='/jobs/view/']")

        for link in job_links[:10]:  # Get up to 10 from this page
            try:
                href = await link.get_attribute("href")
                if not href or '/jobs/view/' not in href:
                    continue

                # Extract job ID from URL
                if '/jobs/view/' in href:
                    job_id = href.split('/jobs/view/')[1].split('?')[0].split('/')[0]
                    full_url = f"https://www.linkedin.com/jobs/view/{job_id}/"

                    # Get job title from the link
                    title = await link.text_content()
                    if title:
                        title = title.strip()

                    if full_url and title:
                        jobs.append({
                            'url': full_url,
                            'title': title,
                            'company': 'TBD',
                            'location': location,
                            'source': 'linkedin'
                        })
            except Exception as e:
                continue

        return jobs
    except Exception as e:
        print(f"Error extracting LinkedIn jobs: {e}")
        return []

async def extract_job_details(page: Page, job_url: str) -> Optional[Dict]:
    """Navigate to individual job page and extract full details."""
    try:
        await page.goto(job_url, wait_until="load", timeout=15000)
        await page.wait_for_timeout(2000)

        # Extract title
        title_elem = await page.query_selector("h1[data-job-details-top-card-job-title]")
        title = await title_elem.text_content() if title_elem else None
        if title:
            title = title.strip()

        # Extract company
        company_elem = await page.query_selector("a[data-job-details-top-card-company-name]")
        company = await company_elem.text_content() if company_elem else None
        if company:
            company = company.strip()

        # Extract location
        location_elem = await page.query_selector("[data-job-details-top-card-job-location-name]")
        location = await location_elem.text_content() if location_elem else "Unknown"
        if location:
            location = location.strip()

        # Extract salary if present
        salary_elem = await page.query_selector("[data-job-details-top-card-salary-info-icon-wrapper]")
        salary = await salary_elem.text_content() if salary_elem else "Not listed"
        if salary:
            salary = salary.strip()
        else:
            salary = "Not listed"

        # Extract full description
        desc_elem = await page.query_selector(".show-more-less-html__markup")
        description = await desc_elem.text_content() if desc_elem else ""
        if description:
            description = description.strip()

        # Determine remote status
        remote = "onsite"
        if description and "remote" in description.lower():
            remote = "remote"
        elif location and "remote" in location.lower():
            remote = "remote"

        if not title or not company:
            return None

        return {
            'title': title,
            'company': company,
            'location': location,
            'salary': salary,
            'description': description,
            'remote': remote,
            'url': job_url
        }
    except Exception as e:
        print(f"Error extracting job details from {job_url}: {e}")
        return None

async def scout_linkedin_location(context: BrowserContext, search_query: str, location: str) -> List[Dict]:
    """Scout LinkedIn for jobs in a specific location."""
    page = await context.new_page()
    jobs_found = []

    try:
        # Build LinkedIn search URL
        query_encoded = search_query.replace(" ", "%20")
        location_encoded = location.replace(" ", "%20")
        search_url = f"https://www.linkedin.com/jobs/search/?keywords={query_encoded}&location={location_encoded}&f_TPR=r604800"

        print(f"\nSearching: {search_query} in {location}")
        print(f"URL: {search_url}")

        await page.goto(search_url, wait_until="load", timeout=15000)
        await page.wait_for_timeout(2000)

        # Extract job listings from search results
        listings = await extract_linkedin_jobs(page, search_query, location)
        print(f"Found {len(listings)} job listings on search page")

        # For each job, navigate to it and extract full details
        for listing in listings:
            if len(jobs_found) >= 5:  # Limit to 5 per search to avoid too many requests
                break

            print(f"  Extracting: {listing['title']} @ {listing['company']}")
            details = await extract_job_details(page, listing['url'])

            if details:
                jobs_found.append(details)
                print(f"    ✓ Extracted")
            else:
                print(f"    ✗ Failed to extract details")

    except Exception as e:
        print(f"Error scouting LinkedIn location: {e}")

    finally:
        await page.close()

    return jobs_found

async def scout_jobs() -> int:
    """Main scouting function."""
    jobs_saved = 0
    today = datetime.now().strftime('%Y-%m-%d')

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(Path.home() / ".config" / "chrome-automation"),
            headless=True
        )

        try:
            for search in SEARCHES:
                if jobs_saved >= 10:
                    break

                search_query = search['query']
                location = search['location']

                listings = await scout_linkedin_location(context, search_query, location)

                for job in listings:
                    if jobs_saved >= 10:
                        break

                    url = job['url']

                    # Check if already exists
                    if url_exists_in_db(url) or url_exists_in_directory(url):
                        print(f"  SKIP: Already scouted - {job['title']}")
                        continue

                    # Create job record
                    slug = generate_slug(job['company'], job['title'], url)
                    job_data = {
                        'company': job['company'],
                        'position': job['title'],
                        'url': url,
                        'apply_url': url,
                        'location': job['location'],
                        'remote': job['remote'],
                        'search_priority': 1,
                        'salary_range': job['salary'],
                        'date_posted': 'Unknown',
                        'date_scouted': today,
                        'source': 'linkedin',
                        'description': job['description'],
                        'requirements': [],
                        'nice_to_have': [],
                        'status': 'scouted',
                        'status_history': [
                            {
                                'date': today,
                                'status': 'scouted',
                                'note': f'Found via LinkedIn search: {search_query} in {location}'
                            }
                        ]
                    }

                    # Save to YAML
                    if save_job_yaml(slug, job_data):
                        print(f"  ✓ SAVED: {job['company']} - {job['title']}")

                        # Insert into DB
                        insert_job_to_db(
                            slug, url, url, job['company'], job['title'],
                            job['location'], job['remote'], job['salary'],
                            'Unknown', today, 'linkedin', 1
                        )

                        jobs_saved += 1
                    else:
                        print(f"  ✗ FAILED: Could not save job")

        finally:
            await context.close()

    return jobs_saved

async def main():
    """Main entry point."""
    print("=" * 60)
    print("Job Scouter - LinkedIn")
    print("=" * 60)
    print(f"Target: Find 10 new Software Engineer jobs in Washington State")
    print()

    jobs_saved = await scout_jobs()

    print()
    print("=" * 60)
    print(f"SUCCESS: Saved {jobs_saved} new jobs to data/jobs/")
    print("=" * 60)

if __name__ == "__main__":
    asyncio.run(main())
