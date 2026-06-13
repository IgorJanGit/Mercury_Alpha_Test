#!/usr/bin/env python3
"""Debug script to inspect Indeed page structure."""

import asyncio
from playwright.async_api import async_playwright
import json

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        url = "https://www.indeed.com/jobs?q=Software+Engineer&l=Seattle,WA&sort=date&limit=50"
        print(f"Navigating to: {url}")
        await page.goto(url, wait_until="load", timeout=20000)
        await page.wait_for_timeout(3000)

        # Take screenshot
        await page.screenshot(path="/tmp/indeed_page.png")
        print("Screenshot saved to /tmp/indeed_page.png")

        # Get HTML
        html = await page.content()
        with open("/tmp/indeed_page.html", "w") as f:
            f.write(html)
        print("HTML saved to /tmp/indeed_page.html")

        # Check for different selectors
        print("\nChecking for job card selectors:")

        # Try various selectors
        selectors_to_try = [
            '[data-jk]',
            '.job_seen_beacon',
            '[class*="jobCard"]',
            '[class*="job-item"]',
            'ul.jobsearch-ResultsList li',
            'div[data-testid*="job"]',
            'article',
            '.jobsearch-SerpJobCard',
            'h2.jobTitle',
        ]

        for selector in selectors_to_try:
            try:
                elements = await page.query_selector_all(selector)
                print(f"  '{selector}': {len(elements)} found")
                if elements and len(elements) > 0:
                    # Show first element
                    html = await elements[0].inner_html()
                    print(f"    Sample HTML: {html[:200]}")
            except:
                print(f"  '{selector}': error")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
