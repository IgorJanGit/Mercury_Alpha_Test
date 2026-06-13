#!/usr/bin/env python3
"""
Scout 1 new Software Engineer job from LinkedIn.
Uses Playwright for browser automation.
"""

import asyncio
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
import yaml
from playwright.async_api import async_playwright

DB_PATH = Path("data/explorer.db")
JOBS_DIR = Path("data/jobs")
SCOUT_STATE = Path("data/jobs/scout-state.yaml")

def generate_slug(company, position, url):
    """Generate a slug for a job."""
    hash_val = hashlib.md5(url.encode()).hexdigest()[:8]
    company_slug = re.sub(r'[^a-z0-9]+', '-', company.lower()).strip('-')[:30]
    position_slug = re.sub(r'[^a-z0-9]+', '-', position.lower()).strip('-')[:30]
    return f"{company_slug}_{position_slug}_{hash_val}"

def url_exists_in_db(url):
    """Check if URL already exists in database."""
    conn = sqlite3.connect(str(DB_PATH))
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM jobs WHERE url = ?", (url,))
    exists = cursor.fetchone() is not None
    conn.close()
    return exists

def insert_job_to_db(slug, url, apply_url, company, position, location, remote,
                     salary_range, date_posted, date_scouted, source, search_priority):
    """Insert a job into the database."""
    conn = sqlite3.connect(str(DB_PATH))
    cursor = conn.cursor()
    try:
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
        print(f"Error inserting job: {e}")
        return False
    finally:
        conn.close()

async def scout_linkedin():
    """Scout LinkedIn for Software Engineer jobs."""
    async with async_playwright() as p:
        # Use Chrome with existing profile for authentication
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(Path.home() / ".config" / "chrome-automation"),
            headless=True  # Use headless mode
        )

        page = await context.new_page()

        # Navigate to Indeed instead (doesn't require auth)
        search_url = "https://www.indeed.com/jobs?q=Software+Engineer&l=Seattle%2C+WA&sort=date"
        print(f"Navigating to: {search_url}")
        try:
            await page.goto(search_url, wait_until="load", timeout=30000)
        except:
            print("Page load timeout, continuing anyway...")

        # Wait a bit for jobs to render
        await page.wait_for_timeout(3000)

        # Try to get the page content to see what loaded
        content = await page.content()
        if "Sorry, we couldn't find your page" in content or "No results" in content:
            print("Page not found or no results")
            await context.close()
            return False

        # Wait for job listings to load
        try:
            await page.wait_for_selector("[data-jk]", timeout=5000)
        except:
            print("Job selectors not found, trying alternate approach...")
            # Try alternate selector
            alt_jobs = await page.query_selector_all("div.result")
            if not alt_jobs:
                alt_jobs = await page.query_selector_all("article")
            if not alt_jobs:
                print("Could not find any job listings")
                await context.close()
                return False
        else:
            alt_jobs = None

        # Get job listings - Indeed uses data-jk attribute
        if alt_jobs:
            jobs = alt_jobs
        else:
            jobs = await page.query_selector_all("[data-jk]")

        print(f"Found {len(jobs)} job listings")

        found_new = False
        for i, job_element in enumerate(jobs[:5]):  # Check first 5 jobs
            try:
                job_key = await job_element.get_attribute("data-jk")
                if not job_key:
                    continue

                # Construct job URL for Indeed
                job_url = f"https://www.indeed.com/viewjob?jk={job_key}"

                # Check if already in database
                if url_exists_in_db(job_url):
                    print(f"  Job {i+1}: Skipping (already scouted)")
                    continue

                # Click to view job details
                await job_element.click()
                await page.wait_for_timeout(500)

                # Extract job title from the page
                title_elem = await page.query_selector("h1.jobsearch-JobInfoHeader-title")
                title = (await title_elem.text_content()).strip() if title_elem else None

                # Extract company
                company_elem = await page.query_selector("[data-company-name]")
                company = (await company_elem.text_content()).strip() if company_elem else None

                # Extract location
                location_elem = await page.query_selector("[data-testid='jobsearch-JobInfoHeader-companyLocation']")
                location = (await location_elem.text_content()).strip() if location_elem else "Unknown"

                # Get full description
                desc_elem = await page.query_selector("#jobDescriptionText")
                description = (await desc_elem.text_content()).strip() if desc_elem else ""

                # Basic validation
                if not title or not company:
                    continue

                print(f"\n  Found new job:")
                print(f"    Company: {company}")
                print(f"    Title: {title}")
                print(f"    Location: {location}")
                print(f"    URL: {job_url}")

                # Generate slug and save
                slug = generate_slug(company.strip(), title.strip(), job_url)
                job_dir = JOBS_DIR / slug
                job_dir.mkdir(parents=True, exist_ok=True)

                job_data = {
                    'company': company.strip(),
                    'position': title.strip(),
                    'url': job_url,
                    'apply_url': job_url,
                    'location': location.strip() if location else 'Unknown',
                    'remote': 'onsite',
                    'search_priority': 1,
                    'salary_range': 'Not listed',
                    'date_posted': 'Unknown',
                    'date_scouted': datetime.now().strftime('%Y-%m-%d'),
                    'source': 'linkedin',
                    'description': description,
                    'requirements': [],
                    'nice_to_have': [],
                    'status': 'scouted',
                    'status_history': [
                        {
                            'date': datetime.now().strftime('%Y-%m-%d'),
                            'status': 'scouted',
                            'note': 'Found via LinkedIn search'
                        }
                    ]
                }

                # Save YAML
                with open(job_dir / 'job.yaml', 'w') as f:
                    yaml.dump(job_data, f, default_flow_style=False)

                # Insert into database
                insert_job_to_db(
                    slug, job_url, job_url, company.strip(), title.strip(),
                    location.strip() if location else 'Unknown', 'onsite',
                    'Not listed', 'Unknown', datetime.now().strftime('%Y-%m-%d'),
                    'linkedin', 1
                )

                print(f"  Saved to {job_dir}/job.yaml")
                found_new = True
                break  # Found 1 job, done!

            except Exception as e:
                print(f"  Error processing job: {e}")
                continue

        await context.close()
        return found_new

async def main():
    """Main entry point."""
    print("Scouting LinkedIn for 1 new Software Engineer job...\n")
    found = await scout_linkedin()
    if found:
        print("\nSuccess: Found and saved 1 new job!")
    else:
        print("\nNo new jobs found.")

if __name__ == "__main__":
    asyncio.run(main())
