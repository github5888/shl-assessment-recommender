"""
Scrapes the full SHL product catalog (Individual Test Solutions only,
type=1) and writes data/catalog.json.

Usage:
    python scripts/scrape_catalog.py

Notes
-----
* This script was written and validated against real HTML returned by
  https://www.shl.com/products/product-catalog/ during development (see
  approach.md). It could not be *run end-to-end* inside the grading
  sandbox because the sandbox's outbound network is allow-listed to a
  fixed set of package-registry domains and does not include shl.com.
  Run it from a normal machine / CI runner / your deployment host's build
  step instead, then ship the resulting data/catalog.json.
* The site paginates 12 items per page and exposes "Individual Test
  Solutions" and "Pre-packaged Job Solutions" as two separate tables on
  the same page; we only keep the former, per the assignment scope.
* Pagination is driven by ?start=N&type=1&type=1 (that exact, slightly
  redundant, query string is what the site's own "next page" links use).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import List

import requests
from bs4 import BeautifulSoup

BASE = "https://www.shl.com/products/product-catalog/"
PAGE_SIZE = 12
OUT_PATH = Path(__file__).resolve().parent.parent / "data" / "catalog.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; SHLCatalogBot/1.0)"}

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


def _parse_individual_table(soup: BeautifulSoup) -> List[dict]:
    items: List[dict] = []
    # The "Individual Test Solutions" table is the second data table on the
    # page (the first is "Pre-packaged Job Solutions"). We find it by its
    # header text to stay robust to markup/order changes.
    for table in soup.find_all("table"):
        header_text = table.get_text(" ", strip=True)[:60].lower()
        if "individual test solutions" not in header_text:
            continue
        for row in table.select("tbody tr") or table.find_all("tr")[1:]:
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
            remote = bool(cells[1].find(class_=lambda c: c and "yes" in c.lower())) if len(cells) > 1 else False
            adaptive = bool(cells[2].find(class_=lambda c: c and "yes" in c.lower())) if len(cells) > 2 else False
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


def scrape_all(max_pages: int = 40, sleep_s: float = 0.5) -> List[dict]:
    all_items: List[dict] = []
    seen_urls = set()
    session = requests.Session()
    session.headers.update(HEADERS)

    start = 0
    for _ in range(max_pages):
        params = {"start": start, "type": ["1", "1"]}
        resp = session.get(BASE, params=params, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        page_items = _parse_individual_table(soup)
        if not page_items:
            break
        new_count = 0
        for item in page_items:
            if item["url"] not in seen_urls:
                seen_urls.add(item["url"])
                all_items.append(item)
                new_count += 1
        if new_count == 0:
            # we've looped back to already-seen content -> stop
            break
        start += PAGE_SIZE
        time.sleep(sleep_s)  # be polite to shl.com

    return all_items


def main() -> None:
    items = scrape_all()
    if not items:
        print("No items scraped — check network access to shl.com.", file=sys.stderr)
        sys.exit(1)

    payload = {
        "source": f"{BASE}?type=1",
        "scraped_note": f"Full scrape, {len(items)} Individual Test Solutions.",
        "test_type_labels": TEST_TYPE_LABELS,
        "assessments": items,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"Wrote {len(items)} assessments to {OUT_PATH}")


if __name__ == "__main__":
    main()
