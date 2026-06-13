#!/usr/bin/env python3
"""
Scout Software Engineer jobs from LinkedIn and Indeed.
Improved version with better selectors and error handling.
"""

import asyncio
import sqlite3
import hashlib
import re
import json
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
    """Check if URL already exists in DB or directory."""
    # Check DB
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

    # Check directory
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
    """Save job data to YAML and database."""
    try:
        # Save YAML
        job_dir = JOBS_DIR / slug
        job_dir.mkdir(parents=True, exist_ok=True)
        with open(job_dir / 'job.yaml', 'w') as f:
            yaml.dump(job_data, f, default_flow_style=False, allow_unicode=True)

        # Insert to DB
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

async def extract_job_details(page: Page, url: str) -> Optional[Dict]:
    """Extract job details from LinkedIn job page."""
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_timeout(1000)

        # Try to get page content
        content = await page.content()

        # Extract title - try multiple selectors
        title = None
        for selector in ["h1", "h2[data-test-job-details-top-card-job-title]", ".job-title"]:
            try:
                elem = await page.query_selector(selector)
                if elem:
                    text = await elem.text_content()
                    if text and len(text.strip()) > 0:
                        title = text.strip()
                        break
            except:
                continue

        # Extract company - try multiple selectors
        company = None
        for selector in ["a[data-test-job-details-top-card-company-name]", ".company-name", "h3"]:
            try:
                elem = await page.query_selector(selector)
                if elem:
                    text = await elem.text_content()
                    if text and len(text.strip()) > 0 and len(text.strip()) < 100:
                        company = text.strip()
                        break
            except:
                continue

        # If still no company, try to extract from page content
        if not company and content:
            # Look for company name in meta tags or structured data
            match = re.search(r'"company":{"name":"([^"]+)"', content)
            if match:
                company = match.group(1)

        # Extract location
        location = "Unknown"
        for selector in ["[data-test-job-details-top-card-job-location-name]", ".job-location"]:
            try:
                elem = await page.query_selector(selector)
                if elem:
                    text = await elem.text_content()
                    if text:
                        location = text.strip()
                        break
            except:
                continue

        # Extract salary
        salary_range = "Not listed"
        for selector in ["[data-test-job-details-top-card-salary-info-icon-wrapper]", ".salary"]:
            try:
                elem = await page.query_selector(selector)
                if elem:
                    text = await elem.text_content()
                    if text:
                        salary_range = text.strip()
                        break
            except:
                continue

        # Extract description
        description = ""
        try:
            # Try to get the job description
            desc_elem = await page.query_selector("[id*='description']")
            if desc_elem:
                description = await desc_elem.text_content()
            else:
                # Fall back to main content
                main = await page.query_selector("main")
                if main:
                    description = await main.text_content()
        except:
            description = ""

        if description:
            description = description.strip()[:3000]

        # Validate
        if not title or not company:
            print(f"    Missing title ({title}) or company ({company})")
            return None

        # Determine remote status
        remote = "onsite"
        combined_text = f"{description} {location}".lower()
        if "remote" in combined_text:
            if "onsite" in combined_text or "office" in combined_text:
                remote = "hybrid"
            else:
                remote = "remote"

        return {
            'title': title,
            'company': company,
            'location': location,
            'salary': salary_range,
            'description': description,
            'remote': remote,
            'url': url
        }
    except Exception as e:
        print(f"    Error extracting details: {e}")
        return None

async def scout_linkedin(context: BrowserContext, location: str, max_jobs: int = 10) -> List[Dict]:
    """Scout LinkedIn for Software Engineer jobs in a location."""
    page = await context.new_page()
    jobs_found = []

    try:
        # Navigate to LinkedIn jobs search
        search_url = f"https://www.linkedin.com/jobs/search/?keywords=Software%20Engineer&location={location.replace(' ', '%20')}&f_TPR=r604800"
        print(f"Searching: {location}")
        print(f"URL: {search_url}")

        await page.goto(search_url, wait_until="load", timeout=20000)
        await page.wait_for_timeout(2000)

        # Get job cards
        job_cards = await page.query_selector_all("div.base-card")
        print(f"Found {len(job_cards)} job cards on search page")

        for card in job_cards:
            if len(jobs_found) >= max_jobs:
                break

            try:
                # Try to get job link
                job_link = await card.query_selector("a[href*='/jobs/view/']")
                if not job_link:
                    continue

                href = await job_link.get_attribute("href")
                if not href:
                    continue

                # Clean up URL
                job_url = href.split("?")[0]  # Remove query params
                if not job_url.startswith("http"):
                    job_url = "https://www.linkedin.com" + job_url

                print(f"\n  Processing: {job_url}")

                # Check if already exists
                if url_exists(job_url):
                    print(f"    SKIP: Already scouted")
                    continue

                # Extract details
                details = await extract_job_details(page, job_url)
                if details:
                    jobs_found.append(details)
                    print(f"    ✓ {details['company']} - {details['title']}")
                else:
                    print(f"    ✗ Could not extract details")

            except Exception as e:
                print(f"  Error processing card: {e}")
                continue

    except Exception as e:
        print(f"Error scouting location: {e}")
    finally:
        await page.close()

    return jobs_found

async def main():
    """Main entry point."""
    print("=" * 70)
    print("Software Engineer Job Scouter - LinkedIn")
    print("=" * 70)
    print("Target: Find 10 new Software Engineer jobs in Washington State\n")

    jobs_saved = 0
    today = datetime.now().strftime('%Y-%m-%d')
    locations = ["Seattle, WA", "Bellevue, WA", "Redmond, WA", "Kirkland, WA", "Remote"]

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(Path.home() / ".config" / "chrome-automation"),
            headless=True,
            ignore_https_errors=True
        )

        try:
            for location in locations:
                if jobs_saved >= 10:
                    break

                listings = await scout_linkedin(context, location, max_jobs=5)

                for job in listings:
                    if jobs_saved >= 10:
                        break

                    url = job['url']

                    # Check again
                    if url_exists(url):
                        continue

                    # Create slug and save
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
                                'note': f'Found via LinkedIn search in {location}'
                            }
                        ]
                    }

                    if save_job(slug, job_data):
                        jobs_saved += 1
                        print(f"  ✓ SAVED ({jobs_saved}/10): {job['company']} - {job['title']}")
                    else:
                        print(f"  ✗ FAILED to save job")

        finally:
            await context.close()

    print("\n" + "=" * 70)
    print(f"SUCCESS: Saved {jobs_saved} new jobs to data/jobs/")
    print("=" * 70)

if __name__ == "__main__":
    asyncio.run(main())
