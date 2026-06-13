#!/usr/bin/env python3
"""
Scout Software Engineer jobs using Playwright.
Robust version that handles modern Indeed/LinkedIn layouts.
"""

import asyncio
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional
import yaml
from playwright.async_api import async_playwright, Page, BrowserContext, ElementHandle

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
        exists = cursor.fetchone() is not None
        conn.close()
        return exists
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
    """Save job to files and database."""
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
        print(f"Error saving: {e}")
        return False

async def get_text_safe(element: ElementHandle, selector: str, default: str = "") -> str:
    """Safely extract text from element."""
    try:
        elem = await element.query_selector(selector)
        if elem:
            text = await elem.text_content()
            if text:
                return text.strip()
    except:
        pass
    return default

async def scout_indeed(page: Page, location: str) -> List[Dict]:
    """Scout Indeed for Software Engineer jobs."""
    jobs = []

    try:
        # Search Indeed
        location_param = location.replace(", ", ",")
        search_url = f"https://www.indeed.com/jobs?q=Software+Engineer&l={location_param}&sort=date&limit=50"

        print(f"\n{'='*60}")
        print(f"Searching Indeed: {location}")
        print(f"{'='*60}")

        await page.goto(search_url, wait_until="load", timeout=15000)
        await page.wait_for_timeout(2000)

        # Get job listing divs - Indeed uses multiple selectors
        job_divs = await page.query_selector_all('[data-jk]')
        print(f"Found {len(job_divs)} jobs on Indeed")

        for idx, job_div in enumerate(job_divs[:5]):  # Process first 5 to avoid timeouts
            try:
                # Get job ID
                job_id = await job_div.get_attribute('data-jk')
                if not job_id:
                    continue

                # Extract from search results (faster than clicking into each)
                title = await get_text_safe(job_div, 'h2[class*="jobTitle"]')
                if not title:
                    title = await get_text_safe(job_div, '.jobTitle')
                if not title:
                    title = await get_text_safe(job_div, 'a[href*="/viewjob"]')

                company = await get_text_safe(job_div, '[data-company-name]')
                location_text = await get_text_safe(job_div, '[data-testid="text-location"]')

                # Build URL
                job_url = f"https://www.indeed.com/viewjob?jk={job_id}"

                print(f"\n  Job {idx + 1}: {title}")
                print(f"    Company: {company}")
                print(f"    URL: {job_url}")

                # Check if already scouted
                if url_exists(job_url):
                    print(f"    STATUS: Already scouted - SKIP")
                    continue

                # Click to get full details
                try:
                    link = await job_div.query_selector('a[href*="/viewjob"]')
                    if link:
                        await link.click()
                        await page.wait_for_timeout(1000)

                        # Try to get description
                        desc_elem = await page.query_selector('#jobDescriptionText')
                        if desc_elem:
                            description = await desc_elem.text_content()
                        else:
                            description = ""

                        # Try to get salary
                        salary_elem = await page.query_selector('.salary-snippet')
                        salary = await salary_elem.text_content() if salary_elem else "Not listed"
                        if salary:
                            salary = salary.strip()

                        # Go back to results
                        await page.go_back()
                        await page.wait_for_timeout(500)
                except:
                    description = ""
                    salary = "Not listed"

                if not title or not company:
                    print(f"    STATUS: Missing data - SKIP")
                    continue

                # Determine remote status
                remote = "onsite"
                full_text = f"{description} {location_text}".lower()
                if "remote" in full_text:
                    if "hybrid" in full_text:
                        remote = "hybrid"
                    else:
                        remote = "remote"

                # Create job record
                job_data = {
                    'company': company,
                    'position': title,
                    'url': job_url,
                    'apply_url': job_url,
                    'location': location_text or location,
                    'remote': remote,
                    'search_priority': 1,
                    'salary_range': salary,
                    'date_posted': 'Unknown',
                    'date_scouted': datetime.now().strftime('%Y-%m-%d'),
                    'source': 'indeed',
                    'description': description[:2000] if description else "",
                    'requirements': [],
                    'nice_to_have': [],
                    'status': 'scouted',
                    'status_history': [{
                        'date': datetime.now().strftime('%Y-%m-%d'),
                        'status': 'scouted',
                        'note': f'Found via Indeed search in {location}'
                    }]
                }

                # Save job
                slug = generate_slug(company, title, job_url)
                if save_job(slug, job_data):
                    print(f"    STATUS: SAVED ✓")
                    jobs.append(job_data)
                else:
                    print(f"    STATUS: SAVE FAILED ✗")

            except Exception as e:
                print(f"  Error processing job: {e}")
                continue

    except Exception as e:
        print(f"Error scouting Indeed: {e}")

    return jobs

async def main():
    """Main entry point."""
    print("\n" + "="*70)
    print("SCOUT JOB POSTINGS")
    print("="*70)
    print("Target: 10 new Software Engineer positions in Washington State")

    locations = ["Seattle, WA", "Bellevue, WA", "Redmond, WA", "Kirkland, WA", "Remote"]
    total_saved = 0

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        try:
            for location in locations:
                if total_saved >= 10:
                    print("\n" + "="*70)
                    print(f"TARGET REACHED: Saved 10 jobs")
                    print("="*70)
                    break

                new_jobs = await scout_indeed(page, location)
                total_saved += len(new_jobs)

                if total_saved >= 10:
                    break

        finally:
            await browser.close()

    print("\n" + "="*70)
    print(f"FINAL RESULT: Saved {total_saved} new jobs")
    print("="*70)

if __name__ == "__main__":
    asyncio.run(main())
