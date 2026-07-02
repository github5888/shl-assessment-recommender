from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup

URL = "https://www.shl.com/products/product-catalog/?start=0&type=1&type=1"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto(URL, wait_until="networkidle", timeout=30000)
    page.wait_for_timeout(1500)
    html = page.content()
    browser.close()

with open("debug_page.html", "w", encoding="utf-8") as f:
    f.write(html)

soup = BeautifulSoup(html, "html.parser")
tables = soup.find_all("table")
print(f"Found {len(tables)} <table> elements on the page.\n")

for i, t in enumerate(tables):
    text = t.get_text(" ", strip=True)
    print(f"--- Table {i} (first 200 chars) ---")
    print(text[:200])
    print()

print("Saved full HTML to debug_page.html — open it in a text editor if needed.")
print()
print("Occurrences of 'Individual' in page text:", html.count("Individual"))
print("Occurrences of '<table' in page text:", html.count("<table"))