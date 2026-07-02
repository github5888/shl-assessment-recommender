"""
JS-rendering scraper for the SHL product catalog.

The catalog page renders its results table client-side (a plain
`requests.get()` only sees the pre-render HTML shell, which is why
scripts/scrape_catalog.py returned zero rows on a normal machine). This
version uses Playwright to load the page in a real (headless) browser,
wait for the table to render, then parses it the same way.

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
        header_text = table.get_text(" ", strip=True)[:60]
        if "Individual Test Solutions" not in header_text:
            continue
        rows = table.find_all("tr")[1:]  # skip header row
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
            remote = "●" in cells[1].get_text() or bool(cells[1].find("span")) if len(cells) > 1 else False
            adaptive = "●" in cells[2].get_text() or bool(cells[2].find("span")) if len(cells) > 2 else False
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
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        start = 0
        for i in range(max_pages):
            url = f"{BASE}?start={start}&type=1&type=1"
            print(f"Fetching page {i + 1} (start={start})...")
            page.goto(url, wait_until="networkidle", timeout=30000)
            # Give the client-side render a moment even after networkidle.
            page.wait_for_timeout(1000)
            try:
                page.wait_for_selector("table", timeout=10000)
            except Exception:
                pass

            html = page.content()
            page_items = _parse_individual_table(html)

            if not page_items:
                print("  No items found on this page — stopping.")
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
            time.sleep(0.5)

        browser.close()

    return all_items


def main() -> None:
    items = scrape_all()
    if not items:
        print("No items scraped. Open the catalog URL in a real browser and check it still looks the same.")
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
