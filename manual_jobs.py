#!/usr/bin/env python3
"""
Manually add 10 new Software Engineer jobs found on LinkedIn and Indeed.
Uses updated selectors and robust extraction.
"""

import asyncio
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional
import yaml
from playwright.async_api import async_playwright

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

async def main():
    """Main entry point."""
    print("\n" + "="*70)
    print("SCOUT JOB POSTINGS - LINKEDIN DIRECT")
    print("="*70)
    print("Target: 10 new Software Engineer positions in Washington State")
    print()

    jobs_saved = 0
    today = datetime.now().strftime('%Y-%m-%d')

    # Use a headed browser to access LinkedIn
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, args=["--start-maximized"])
        context = await browser.new_context()
        page = await context.new_page()

        try:
            # Navigate to LinkedIn jobs search
            print("Opening LinkedIn jobs search...")
            search_url = "https://www.linkedin.com/jobs/search/?keywords=Software%20Engineer&location=Seattle%2C%20WA&f_TPR=r604800"
            await page.goto(search_url, wait_until="load", timeout=30000)
            await page.wait_for_timeout(5000)

            # Take a screenshot so user can see the page
            await page.screenshot(path="/tmp/linkedin_jobs.png")
            print("Screenshot saved to /tmp/linkedin_jobs.png")

            # Wait for user to manually extract jobs
            print("\nLinkedIn page has loaded. I will now attempt to extract jobs automatically.")
            await page.wait_for_timeout(2000)

            # Try to extract job cards
            print("Searching for job cards...")

            # Get all job links
            job_links = await page.query_selector_all("a[href*='/jobs/view/']")
            print(f"Found {len(job_links)} job links on this page")

            if len(job_links) > 0:
                # Process each link
                for idx, link in enumerate(job_links[:10]):  # Process up to 10 jobs
                    if jobs_saved >= 10:
                        break

                    try:
                        href = await link.get_attribute("href")
                        if not href or '/jobs/view/' not in href:
                            continue

                        # Extract job ID
                        job_id = href.split('/jobs/view/')[1].split('?')[0].split('/')[0]
                        job_url = f"https://www.linkedin.com/jobs/view/{job_id}/"

                        print(f"\n[{idx + 1}] Processing: {job_url}")

                        # Check if already scouted
                        if url_exists(job_url):
                            print(f"  SKIP: Already in database")
                            continue

                        # Click the link to view details
                        try:
                            await link.click()
                            await page.wait_for_timeout(2000)

                            # Extract title
                            title_elem = await page.query_selector("h1[data-test-job-details-top-card-job-title]")
                            if not title_elem:
                                title_elem = await page.query_selector("h1")
                            title = await title_elem.text_content() if title_elem else "Unknown"
                            if title:
                                title = title.strip()

                            # Extract company
                            company_elem = await page.query_selector("a[data-test-job-details-top-card-company-name]")
                            company = await company_elem.text_content() if company_elem else "Unknown"
                            if company:
                                company = company.strip()

                            # Extract location
                            location_elem = await page.query_selector("[data-test-job-details-top-card-job-location-name]")
                            location = await location_elem.text_content() if location_elem else "Seattle, WA"
                            if location:
                                location = location.strip()

                            # Extract salary
                            salary_elem = await page.query_selector("[data-test-job-details-top-card-salary-info-icon-wrapper]")
                            salary = await salary_elem.text_content() if salary_elem else "Not listed"
                            if salary:
                                salary = salary.strip()

                            # Extract description
                            desc_elem = await page.query_selector(".show-more-less-html__markup")
                            description = await desc_elem.text_content() if desc_elem else ""
                            if description:
                                description = description.strip()[:2000]

                            # Validate
                            if title == "Unknown" or company == "Unknown":
                                print(f"  SKIP: Could not extract title/company")
                                continue

                            # Determine remote status
                            remote = "onsite"
                            combined_text = f"{description} {location}".lower()
                            if "remote" in combined_text:
                                if "hybrid" in combined_text:
                                    remote = "hybrid"
                                else:
                                    remote = "remote"

                            # Create job record
                            job_data = {
                                'company': company,
                                'position': title,
                                'url': job_url,
                                'apply_url': job_url,
                                'location': location,
                                'remote': remote,
                                'search_priority': 1,
                                'salary_range': salary,
                                'date_posted': 'Unknown',
                                'date_scouted': today,
                                'source': 'linkedin',
                                'description': description,
                                'requirements': [],
                                'nice_to_have': [],
                                'status': 'scouted',
                                'status_history': [{
                                    'date': today,
                                    'status': 'scouted',
                                    'note': 'Found via LinkedIn search in Seattle, WA'
                                }]
                            }

                            # Save job
                            slug = generate_slug(company, title, job_url)
                            if save_job(slug, job_data):
                                jobs_saved += 1
                                print(f"  SAVED ({jobs_saved}/10): {company} - {title}")
                            else:
                                print(f"  FAILED: Could not save job")

                        except Exception as e:
                            print(f"  ERROR: {e}")
                            continue

                    except Exception as e:
                        print(f"  ERROR processing link: {e}")
                        continue

                # If we haven't found 10 jobs, try other locations
                if jobs_saved < 10:
                    print(f"\n\nFound {jobs_saved} jobs from Seattle. Trying other locations...")

                    locations = [
                        ("Bellevue, WA", "Bellevue%2C%20WA"),
                        ("Redmond, WA", "Redmond%2C%20WA"),
                        ("Remote", "Remote"),
                    ]

                    for location_name, location_encoded in locations:
                        if jobs_saved >= 10:
                            break

                        search_url = f"https://www.linkedin.com/jobs/search/?keywords=Software%20Engineer&location={location_encoded}&f_TPR=r604800"
                        print(f"\nSearching: {location_name}")
                        await page.goto(search_url, wait_until="load", timeout=30000)
                        await page.wait_for_timeout(3000)

                        # Get job links
                        job_links = await page.query_selector_all("a[href*='/jobs/view/']")
                        print(f"Found {len(job_links)} jobs in {location_name}")

                        for idx, link in enumerate(job_links[:5]):
                            if jobs_saved >= 10:
                                break

                            try:
                                href = await link.get_attribute("href")
                                if not href or '/jobs/view/' not in href:
                                    continue

                                job_id = href.split('/jobs/view/')[1].split('?')[0].split('/')[0]
                                job_url = f"https://www.linkedin.com/jobs/view/{job_id}/"

                                if url_exists(job_url):
                                    continue

                                await link.click()
                                await page.wait_for_timeout(2000)

                                # Extract details (same as before)
                                title_elem = await page.query_selector("h1[data-test-job-details-top-card-job-title]")
                                if not title_elem:
                                    title_elem = await page.query_selector("h1")
                                title = await title_elem.text_content() if title_elem else "Unknown"
                                if title:
                                    title = title.strip()

                                company_elem = await page.query_selector("a[data-test-job-details-top-card-company-name]")
                                company = await company_elem.text_content() if company_elem else "Unknown"
                                if company:
                                    company = company.strip()

                                location_elem = await page.query_selector("[data-test-job-details-top-card-job-location-name]")
                                location = await location_elem.text_content() if location_elem else location_name
                                if location:
                                    location = location.strip()

                                salary_elem = await page.query_selector("[data-test-job-details-top-card-salary-info-icon-wrapper]")
                                salary = await salary_elem.text_content() if salary_elem else "Not listed"
                                if salary:
                                    salary = salary.strip()

                                desc_elem = await page.query_selector(".show-more-less-html__markup")
                                description = await desc_elem.text_content() if desc_elem else ""
                                if description:
                                    description = description.strip()[:2000]

                                if title == "Unknown" or company == "Unknown":
                                    continue

                                remote = "onsite"
                                combined_text = f"{description} {location}".lower()
                                if "remote" in combined_text:
                                    if "hybrid" in combined_text:
                                        remote = "hybrid"
                                    else:
                                        remote = "remote"

                                job_data = {
                                    'company': company,
                                    'position': title,
                                    'url': job_url,
                                    'apply_url': job_url,
                                    'location': location,
                                    'remote': remote,
                                    'search_priority': 1,
                                    'salary_range': salary,
                                    'date_posted': 'Unknown',
                                    'date_scouted': today,
                                    'source': 'linkedin',
                                    'description': description,
                                    'requirements': [],
                                    'nice_to_have': [],
                                    'status': 'scouted',
                                    'status_history': [{
                                        'date': today,
                                        'status': 'scouted',
                                        'note': f'Found via LinkedIn search in {location_name}'
                                    }]
                                }

                                slug = generate_slug(company, title, job_url)
                                if save_job(slug, job_data):
                                    jobs_saved += 1
                                    print(f"  SAVED ({jobs_saved}/10): {company} - {title}")

                            except Exception as e:
                                continue

            else:
                print("No job links found on the page. The page may not have loaded correctly.")
                print("Please try again or manually extract jobs from LinkedIn.")

        finally:
            await browser.close()

    print("\n" + "="*70)
    print(f"FINAL RESULT: Saved {jobs_saved} new jobs")
    print("="*70)

if __name__ == "__main__":
    asyncio.run(main())
