"""
JS-rendering scraper for the SHL product catalog, with anti-bot-detection
tweaks (the site's CDN returns 403 to a default headless Chromium).

Setup (one-time):
    pip install playwright
    playwright install chromium

Usage:
    python scripts/scrape_catalog_playwright.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import List

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

BASE = "https://www.shl.com/products/product-catalog/"
PAGE_SIZE = 12
OUT_PATH = Path(__file__).resolve().parent.parent / "data" / "catalog.json"

REAL_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

TEST_TYPE_LABELS = {
    "A": "Ability & Aptitude",
    "B": "Biodata & Situational Judgement",
    "C": "Competencies",
    "D": "Development & 360",
    "E": "Assessment Exercises",
    "K": "Knowledge & Skills",
    "P": "Personality & Behavior",
    "S": "Simulations",
}


def _parse_individual_table(html: str) -> List[dict]:
    soup = BeautifulSoup(html, "html.parser")
    items: List[dict] = []
    for table in soup.find_all("table"):
        header_text = table.get_text(" ", strip=True)[:80]
        if "Individual Test Solutions" not in header_text:
            continue
        rows = table.find_all("tr")[1:]
        for row in rows:
            cells = row.find_all("td")
            if not cells:
                continue
            link = cells[0].find("a")
            if not link:
                continue
            name = link.get_text(strip=True)
            url = link.get("href", "")
            if url.startswith("/"):
                url = "https://www.shl.com" + url
            remote = bool(cells[1].find(True)) if len(cells) > 1 else False
            adaptive = bool(cells[2].find(True)) if len(cells) > 2 else False
            test_type_text = cells[-1].get_text(" ", strip=True) if cells else ""
            test_types = [c for c in test_type_text.split() if c in TEST_TYPE_LABELS]
            items.append(
                {
                    "name": name,
                    "url": url,
                    "test_type": test_types,
                    "remote_testing": remote,
                    "adaptive_irt": adaptive,
                }
            )
    return items


def scrape_all(max_pages: int = 40) -> List[dict]:
    all_items: List[dict] = []
    seen_urls = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,  # visible browser is far less likely to be WAF-blocked
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        )
        context = browser.new_context(
            user_agent=REAL_UA,
            viewport={"width": 1366, "height": 900},
            locale="en-US",
        )
        # Hide the most common automation fingerprint.
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        page = context.new_page()

        start = 0
        for i in range(max_pages):
            url = f"{BASE}?start={start}&type=1&type=1"
            print(f"Fetching page {i + 1} (start={start})...")
            try:
                resp = page.goto(url, wait_until="networkidle", timeout=30000)
                print(f"  HTTP status: {resp.status if resp else 'unknown'}")
            except Exception as e:
                print(f"  Navigation error: {e}")
                break

            page.wait_for_timeout(1500)
            try:
                page.wait_for_selector("table", timeout=10000)
            except Exception:
                pass

            html = page.content()
            page_items = _parse_individual_table(html)

            if not page_items:
                print("  No items found on this page — stopping.")
                Path("debug_page.html").write_text(html, encoding="utf-8")
                print("  Saved debug_page.html for inspection.")
                break

            new_count = 0
            for item in page_items:
                if item["url"] not in seen_urls:
                    seen_urls.add(item["url"])
                    all_items.append(item)
                    new_count += 1

            print(f"  Found {len(page_items)} rows, {new_count} new.")

            if new_count == 0:
                break

            start += PAGE_SIZE
            time.sleep(1.0)

        browser.close()

    return all_items


def main() -> None:
    items = scrape_all()
    if not items:
        print("No items scraped.")
        return

    payload = {
        "source": f"{BASE}?type=1",
        "scraped_note": f"Full scrape via Playwright (JS-rendered), {len(items)} Individual Test Solutions.",
        "test_type_labels": TEST_TYPE_LABELS,
        "assessments": items,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"\nWrote {len(items)} assessments to {OUT_PATH}")


if __name__ == "__main__":
    main()
