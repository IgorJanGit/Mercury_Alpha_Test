#!/usr/bin/env python3
"""
Scout Software Engineer jobs from Indeed and LinkedIn.
Uses headed browser to bypass LinkedIn headless detection.
"""

import asyncio
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional
import yaml
from playwright.async_api import async_playwright, Page, BrowserContext

DB_PATH = Path("data/explorer.db")
JOBS_DIR = Path("data/jobs")

def generate_slug(company: str, position: str, url: str) -> str:
    """Generate a slug for a job."""
    hash_val = hashlib.md5(url.encode()).hexdigest()[:8]
    company_slug = re.sub(r'[^a-z0-9]+', '-', company.lower()).strip('-')[:30]
    position_slug = re.sub(r'[^a-z0-9]+', '-', position.lower()).strip('-')[:30]
    return f"{company_slug}_{position_slug}_{hash_val}"

def url_exists(url: str) -> bool:
    """Check if URL already exists."""
    try:
        conn = sqlite3.connect(str(DB_PATH))
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM jobs WHERE url = ?", (url,))
        if cursor.fetchone():
            conn.close()
            return True
        conn.close()
    except:
        pass

    for job_dir in JOBS_DIR.glob("*/job.yaml"):
        try:
            with open(job_dir, 'r') as f:
                data = yaml.safe_load(f)
                if data and data.get('url') == url:
                    return True
        except:
            continue
    return False

def save_job(slug: str, job_data: Dict) -> bool:
    """Save job to YAML and DB."""
    try:
        job_dir = JOBS_DIR / slug
        job_dir.mkdir(parents=True, exist_ok=True)
        with open(job_dir / 'job.yaml', 'w') as f:
            yaml.dump(job_data, f, default_flow_style=False, allow_unicode=True)

        conn = sqlite3.connect(str(DB_PATH))
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO jobs
            (slug, url, apply_url, company, position, location, remote,
             salary_range, date_posted, date_scouted, source, search_priority, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'scouted')
        """, (slug, job_data['url'], job_data['apply_url'], job_data['company'],
              job_data['position'], job_data['location'], job_data['remote'],
              job_data['salary_range'], job_data['date_posted'],
              job_data['date_scouted'], job_data['source'], job_data['search_priority']))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error saving job: {e}")
        return False

async def extract_indeed_job(page: Page, job_key: str, location: str) -> Optional[Dict]:
    """Extract job details from Indeed."""
    try:
        url = f"https://www.indeed.com/viewjob?jk={job_key}"
        await page.goto(url, wait_until="domcontentloaded", timeout=15000)
        await page.wait_for_timeout(500)

        # Extract title
        title_elem = await page.query_selector("h1.jobsearch-JobInfoHeader-title")
        title = await title_elem.text_content() if title_elem else None
        if title:
            title = title.strip()

        # Extract company
        company_elem = await page.query_selector("[data-company-name]")
        company = await company_elem.text_content() if company_elem else None
        if company:
            company = company.strip()

        # Extract salary if present
        salary_elem = await page.query_selector(".salary-snippet")
        salary = await salary_elem.text_content() if salary_elem else "Not listed"
        if salary:
            salary = salary.strip()
        else:
            salary = "Not listed"

        # Extract description
        desc_elem = await page.query_selector("#jobDescriptionText")
        description = await desc_elem.text_content() if desc_elem else ""
        if description:
            description = description.strip()[:3000]

        if not title or not company:
            return None

        # Determine remote status
        remote = "onsite"
        combined = f"{description} {location}".lower()
        if "remote" in combined:
            if "onsite" in combined or "office" in combined:
                remote = "hybrid"
            else:
                remote = "remote"

        return {
            'title': title,
            'company': company,
            'location': location,
            'salary': salary,
            'description': description,
            'remote': remote,
            'url': url
        }
    except Exception as e:
        print(f"    Error extracting Indeed job: {e}")
        return None

async def scout_indeed(page: Page, location: str, max_jobs: int = 5) -> List[Dict]:
    """Scout Indeed for jobs."""
    jobs_found = []

    try:
        location_encoded = location.replace(", ", ",").replace(" ", "+")
        search_url = f"https://www.indeed.com/jobs?q=Software+Engineer&l={location_encoded}&sort=date"

        print(f"Searching Indeed: {location}")
        print(f"URL: {search_url}")

        await page.goto(search_url, wait_until="load", timeout=15000)
        await page.wait_for_timeout(2000)

        # Get job cards
        job_cards = await page.query_selector_all("div.job_seen_beacon")
        print(f"Found {len(job_cards)} job cards")

        for card in job_cards:
            if len(jobs_found) >= max_jobs:
                break

            try:
                # Get job key
                job_key = await card.get_attribute("data-jk")
                if not job_key:
                    continue

                print(f"\n  Processing Indeed job: {job_key}")

                # Check if already exists
                url = f"https://www.indeed.com/viewjob?jk={job_key}"
                if url_exists(url):
                    print(f"    SKIP: Already scouted")
                    continue

                # Extract details
                details = await extract_indeed_job(page, job_key, location)
                if details:
                    jobs_found.append(details)
                    print(f"    ✓ {details['company']} - {details['title']}")
                else:
                    print(f"    ✗ Could not extract")

            except Exception as e:
                print(f"  Error: {e}")
                continue

    except Exception as e:
        print(f"Error scouting Indeed: {e}")

    return jobs_found

async def main():
    """Main entry point."""
    print("=" * 70)
    print("Software Engineer Job Scouter - Indeed/LinkedIn")
    print("=" * 70)
    print("Target: Find 10 new Software Engineer jobs in Washington State\n")

    jobs_saved = 0
    today = datetime.now().strftime('%Y-%m-%d')
    locations = ["Seattle, WA", "Bellevue, WA", "Redmond, WA", "Kirkland, WA"]

    async with async_playwright() as p:
        # Use headed browser to bypass LinkedIn detection
        browser = await p.chromium.launch(headless=False, args=["--start-maximized"])
        context = await browser.new_context()
        page = await context.new_page()

        try:
            for location in locations:
                if jobs_saved >= 10:
                    break

                listings = await scout_indeed(page, location, max_jobs=5)

                for job in listings:
                    if jobs_saved >= 10:
                        break

                    url = job['url']

                    if url_exists(url):
                        continue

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
                        'source': 'indeed',
                        'description': job['description'],
                        'requirements': [],
                        'nice_to_have': [],
                        'status': 'scouted',
                        'status_history': [
                            {
                                'date': today,
                                'status': 'scouted',
                                'note': f'Found via Indeed search in {location}'
                            }
                        ]
                    }

                    if save_job(slug, job_data):
                        jobs_saved += 1
                        print(f"  ✓ SAVED ({jobs_saved}/10)")
                    else:
                        print(f"  ✗ FAILED to save")

        finally:
            await browser.close()

    print("\n" + "=" * 70)
    print(f"SUCCESS: Saved {jobs_saved} new jobs to data/jobs/")
    print("=" * 70)

if __name__ == "__main__":
    asyncio.run(main())
