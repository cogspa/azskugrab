from pathlib import Path
import csv, re, time, random
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

STORE_URL = "https://www.amazon.com/stores/page/DE8997F2-200F-44B2-8298-B6A17DD68335?ingress=2&lp_context_asin=B0F8K47S9W&ref_=ast_bln"
OUTPUT = Path("qb_brakepads_fitment.csv")
START_WITH_SKU = "1000-0052C"          # process this one first, then the rest

# --- helpers ---------------------------------------------------------------

SKU_RE = re.compile(r"\b(10\d{2}-\d{4}[A-Z]?)\b")  # e.g., 1000-0052C, 1000-1159G
COMPAT_RE = re.compile(r"(Compatible with.*)", re.IGNORECASE)

def clean_text(s: str) -> str:
    return " ".join(s.split())

def extract_sku(text: str) -> str | None:
    m = SKU_RE.search(text)
    return m.group(1) if m else None

def extract_compatibility(title: str, bullets: str) -> str:
    # Prefer explicit "Compatible with ..." phrase from title, fall back to bullets
    m = COMPAT_RE.search(title) or COMPAT_RE.search(bullets)
    return clean_text(m.group(1)) if m else ""

# --- main -----------------------------------------------------------------

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=50)   # headful is safer on Amazon
        context = browser.new_context(
            viewport={"width": 1400, "height": 900},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"),
        )
        page = context.new_page()
        page.goto(STORE_URL, timeout=90_000)
        page.wait_for_load_state("networkidle")

        # Grab product detail links from the grid (Brand Store tiles link to /dp/…)
        # Using JS to collect unique, absolute hrefs
        pdp_links = page.eval_on_selector_all(
            'a[href*="/dp/"]',
            "els => Array.from(new Set(els.map(e => e.href)))"
        )

        # Reorder so the START_WITH_SKU (if present in tile text) is first.
        # If the tile doesn’t show the SKU, we’ll reorder again after visiting.
        # For now, just move any link whose text contains the start SKU to front:
        tile_texts = page.eval_on_selector_all(
            'a[href*="/dp/"]',
            "els => els.map(e => e.innerText)"
        )
        for href, txt in list(zip(pdp_links, tile_texts)):
            if START_WITH_SKU in txt:
                pdp_links.remove(href)
                pdp_links.insert(0, href)
                break

        rows = []
        seen = set()

        # Visit each PDP one by one (slow and gentle for Amazon)
        for idx, href in enumerate(pdp_links, 1):
            if href in seen: 
                continue
            seen.add(href)

            try:
                page.goto(href, timeout=90_000)
                page.wait_for_selector("#productTitle", timeout=30_000)
            except PWTimeout:
                print("Timeout loading", href)
                continue

            # Collect fields
            try:
                title = clean_text(page.inner_text("#productTitle"))
            except PWTimeout:
                title = ""

            # Bullets are helpful for fallback compatibility text
            bullets = ""
            try:
                bullets = clean_text(page.locator("#feature-bullets").inner_text())
            except Exception:
                pass

            # ASIN (often stored in a meta tag or in detail bullets)
            asin = ""
            try:
                asin = page.get_attribute('input#ASIN', 'value') or ""
            except Exception:
                pass

            # SKU from title or bullets (e.g., “Pads (1000-0052C) …”)
            sku = extract_sku(title) or extract_sku(bullets) or ""

            # If we haven’t processed START_WITH_SKU yet, and this page has it,
            # prepend existing rows so this row becomes first in the CSV.
            if START_WITH_SKU and sku == START_WITH_SKU and rows:
                # we’ll insert at front and continue normal order for the rest
                pass

            compat = extract_compatibility(title, bullets)

            rows.append({
                "sku": sku,
                "asin": asin,
                "url": href,
                "title": title,
                "compatibility": compat,
                "source": "title" if "Compatible with" in title else ("bullets" if "Compatible with" in bullets else "")
            })

            # polite delay to reduce bot flags
            time.sleep(random.uniform(1.5, 3.0))

        # Optional: move START_WITH_SKU row to top if found
        if START_WITH_SKU:
            i = next((i for i,r in enumerate(rows) if r["sku"] == START_WITH_SKU), None)
            if i not in (None, 0):
                rows.insert(0, rows.pop(i))

        # Write CSV
        with OUTPUT.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["sku","asin","url","title","compatibility","source"])
            w.writeheader()
            w.writerows(rows)

        print(f"Wrote {len(rows)} rows to {OUTPUT.resolve()}")
        context.close()
        browser.close()

if __name__ == "__main__":
    main()
