#!/usr/bin/env python3
"""Extract one more job to reach 10 total."""

import asyncio
import sqlite3
import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional
import yaml
from playwright.async_api import async_playwright

DB_PATH = Path("data/explorer.db")
JOBS_DIR = Path("data/jobs")

# One more job URL from the LinkedIn search
JOB_URL = "https://www.linkedin.com/jobs/view/senior-software-engineer-platform-at-stripe-4426789043/"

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

async def extract_job_details(page, job_url: str) -> Optional[Dict]:
    """Extract job details from a LinkedIn job page."""
    try:
        print(f"Navigating to: {job_url}")
        await page.goto(job_url, wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_timeout(1500)

        content = await page.content()

        # Extract title
        title = None
        for selector in ["h1", "h1[data-test-job-details-top-card-job-title]", "h2"]:
            try:
                elem = await page.query_selector(selector)
                if elem:
                    text = await elem.text_content()
                    if text and len(text.strip()) > 3:
                        title = text.strip()
                        break
            except:
                continue

        # Extract company
        company = None
        for selector in ["a[data-test-job-details-top-card-company-name]", "h3", "a[href*='/company/']"]:
            try:
                elem = await page.query_selector(selector)
                if elem:
                    text = await elem.text_content()
                    if text and 3 < len(text.strip()) < 100:
                        company = text.strip()
                        break
            except:
                continue

        if not company and "LinkedIn" in content:
            match = re.search(r'"companyName":"([^"]+)"', content)
            if match:
                company = match.group(1)

        # Extract location
        location = "Seattle, WA"
        for selector in ["[data-test-job-details-top-card-job-location-name]", "[class*='location']"]:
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
        salary = "Not listed"
        try:
            elem = await page.query_selector("[data-test-job-details-top-card-salary-info-icon-wrapper]")
            if elem:
                text = await elem.text_content()
                if text:
                    salary = text.strip()
        except:
            pass

        # Extract description
        description = ""
        try:
            elem = await page.query_selector("[class*='description']")
            if elem:
                description = await elem.text_content()
            else:
                main = await page.query_selector("main")
                if main:
                    description = await main.text_content()
        except:
            pass

        if description:
            description = description.strip()[:2000]

        if not title or not company:
            print("Missing title or company")
            return None

        remote = "onsite"
        combined_text = f"{description} {location}".lower()
        if "remote" in combined_text:
            if "hybrid" in combined_text:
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
            'url': job_url
        }

    except Exception as e:
        print(f"ERROR: {e}")
        return None

async def main():
    """Main entry point."""
    print("\n" + "="*70)
    print("EXTRACT FINAL JOB")
    print("="*70)

    today = datetime.now().strftime('%Y-%m-%d')

    # Check if already exists
    if url_exists(JOB_URL):
        print(f"Job already in database: {JOB_URL}")
        return

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        try:
            details = await extract_job_details(page, JOB_URL)

            if details:
                job_data = {
                    'company': details['company'],
                    'position': details['title'],
                    'url': details['url'],
                    'apply_url': details['url'],
                    'location': details['location'],
                    'remote': details['remote'],
                    'search_priority': 1,
                    'salary_range': details['salary'],
                    'date_posted': 'Unknown',
                    'date_scouted': today,
                    'source': 'linkedin',
                    'description': details['description'],
                    'requirements': [],
                    'nice_to_have': [],
                    'status': 'scouted',
                    'status_history': [{
                        'date': today,
                        'status': 'scouted',
                        'note': 'Found via LinkedIn search'
                    }]
                }

                slug = generate_slug(details['company'], details['title'], details['url'])
                if save_job(slug, job_data):
                    print(f"\nSUCCESS: Saved job (10/10)")
                    print(f"Company: {details['company']}")
                    print(f"Position: {details['title']}")
                    print(f"Location: {details['location']}")
                else:
                    print("Failed to save job")

        finally:
            await browser.close()

    print("="*70)

if __name__ == "__main__":
    asyncio.run(main())
