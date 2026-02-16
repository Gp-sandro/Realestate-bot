"""
scrape_ssge.py — Scrape ss.ge real estate listings for a given neighborhood.

Usage:
    python execution/scrape_ssge.py --neighborhood vake --type rent --max 15
    python execution/scrape_ssge.py --neighborhood vake --type rent --max 15 --lang ka

Inputs:
    --neighborhood  Neighborhood name (e.g., vake, saburtalo, vera)
    --type          Listing type: rent | sale (default: rent)
    --max           Max listings to fetch (default: 15)
    --lang          Language: en | ka (default: ka)
    --output        Output JSON file path (default: .tmp/listings.json)

Outputs:
    JSON file with array of listing objects:
    [
        {
            "url": "https://home.ss.ge/...",
            "title": "...",
            "price": 800,
            "currency": "USD",
            "rooms": 2,
            "area_sqm": 65,
            "floor": "5/12",
            "description": "...",
            "neighborhood": "vake",
            "images": [...],
            "scraped_at": "2026-02-07T12:00:00Z"
        },
        ...
    ]

Error Handling:
    - HTTP 429: exponential backoff (2s, 4s, 8s, 16s, max 30s)
    - HTTP 5xx: retry 3 times, then skip listing
    - Captcha detection: wait 60s, retry once
    - Rate limit: 1.5s minimum between requests
"""

import argparse
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Optional imports — will be checked at runtime
try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("ERROR: Missing dependencies. Run: pip install requests beautifulsoup4")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE_URLS = {
    "en": "https://home.ss.ge/en/real-estate/l/Flat",
    "ka": "https://home.ss.ge/ka/udzravi-qoneba/l/bina",
}
CITY_ID = 95  # Tbilisi

# Neighborhood name -> subdistrictId mapping for ss.ge
# Discovered by testing IDs against live site (see .tmp/discover_ids.py)
NEIGHBORHOODS = {
    "vake": 47,
    "saburtalo": 3,
    "vera": 23,
    "mtatsminda": 51,
    "didube": 1,
    "chugureti": 31,
    "gldani": 33,
    "nadzaladevi": 41,
    "isani": 10,
    "samgori": 16,
    "dighomi": 4,
    "bagebi": 44,
    "sololaki": 52,
    "ortachala": 14,
    "avlabari": 21,
    "varketili": 9,
    "lilo": 11,
    "vazisubani": 8,
    "kukia": 29,
    "elia": 22,
    "temqa": 37,
    "mukhiani": 40,
    "zahesi": 35,
    "ponichala": 17,
    "navtlughi": 24,
    "vashlijvari": 48,
    "tkhinvali": 50,
    "dighomi_massive": 13,
    "nutsubidze": 42,
    "lotkini": 39,
    "gldanula": 34,
    "ivertubani": 53,
    "abanotubani": 20,
    "avtchala": 32,
}

# Georgian name variants for filtering results by title/URL
# Maps neighborhood key -> list of substrings to match in titles (both KA and EN + URL slugs)
NEIGHBORHOOD_ALIASES = {
    "vake": ["ვაკე", "vakeshi", "vake", "Vake"],
    "saburtalo": ["საბურთალო", "saburtaloze", "saburtalo", "Saburtalo"],
    "vera": ["ვერა", "veraze", "vera", "Vera"],
    "mtatsminda": ["მთაწმინდა", "mtatsmindaze", "mtatsminda", "Mtatsminda"],
    "didube": ["დიდუბე", "didubeshi", "didube", "Didube"],
    "chugureti": ["ჩუღურეთ", "chughuretshi", "chugureti", "Chugureti"],
    "gldani": ["გლდან", "gldanshi", "gldani", "Gldani"],
    "nadzaladevi": ["ნაძალადევ", "nadzaladevshi", "nadzaladevi", "Nadzaladevi"],
    "isani": ["ისან", "isanshi", "isani", "Isani"],
    "samgori": ["სამგორ", "samgorshi", "samgori", "Samgori"],
    "dighomi": ["დიღომ", "dighomshi", "dighomi", "Dighomi", "Digomi"],
    "bagebi": ["ბაგებ", "bagebshi", "bagebi", "Bagebi"],
    "sololaki": ["სოლოლაკ", "sololakshi", "sololaki", "Sololaki"],
    "ortachala": ["ორთაჭალა", "ortatchalashi", "ortachala", "Ortachala"],
    "avlabari": ["ავლაბარ", "avlabarshi", "avlabari", "Avlabari"],
    "varketili": ["ვარკეთილ", "varketilshi", "varketili", "Varketili"],
    "lilo": ["ლილო", "liloshi", "lilo", "Lilo"],
    "vazisubani": ["ვაზისუბან", "vazisubanshi", "vazisubani", "Vazisubani"],
    "kukia": ["კუკია", "kukiaze", "kukia", "Kukia"],
    "elia": ["ელია", "eliaze", "elia", "Elia"],
    "temqa": ["თემქა", "temqaze", "temqa", "Temqa"],
    "mukhiani": ["მუხიან", "muxianshi", "mukhiani", "Mukhiani"],
    "zahesi": ["ზაჰეს", "zahesshi", "zahesi", "Zahesi"],
    "ponichala": ["ფონიჭალა", "fonitchalashi", "ponichala", "Ponichala"],
    "navtlughi": ["ნავთლუღ", "navtlughshi", "navtlughi", "Navtlughi"],
    "vashlijvari": ["ვაშლიჯვარ", "vashlijvarshi", "vashlijvari", "Vashlijvari"],
}

LISTING_TYPES = {
    "en": {"rent": "For-Rent", "sale": "For-Sale"},
    "ka": {"rent": "qiravdeba", "sale": "iyideba"},
}

# Request configuration
REQUEST_DELAY = 1.5         # seconds between requests
MAX_RETRIES = 3
BACKOFF_BASE = 2            # seconds for exponential backoff
BACKOFF_MAX = 30            # max backoff seconds
CAPTCHA_WAIT = 60           # seconds to wait if captcha detected
REQUEST_TIMEOUT = 15        # seconds

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ka;q=0.8",
}

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_DIR = Path(__file__).parent.parent / ".tmp"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "scrape_ssge.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("scrape_ssge")

# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def fetch_with_retry(url: str, session: requests.Session) -> requests.Response | None:
    """
    Fetch a URL with exponential backoff on failure.
    Returns Response on success, None if all retries exhausted.
    """
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)

            # Captcha detection
            if "captcha" in resp.text.lower() or resp.status_code == 403:
                log.warning(f"Captcha/403 detected on attempt {attempt}. Waiting {CAPTCHA_WAIT}s...")
                time.sleep(CAPTCHA_WAIT)
                continue

            # Rate limited
            if resp.status_code == 429:
                wait = min(BACKOFF_BASE ** attempt, BACKOFF_MAX)
                log.warning(f"Rate limited (429). Backing off {wait}s...")
                time.sleep(wait)
                continue

            # Server error
            if resp.status_code >= 500:
                wait = min(BACKOFF_BASE ** attempt, BACKOFF_MAX)
                log.warning(f"Server error {resp.status_code}. Retry {attempt}/{MAX_RETRIES} in {wait}s...")
                time.sleep(wait)
                continue

            # Success
            resp.raise_for_status()
            return resp

        except requests.RequestException as e:
            wait = min(BACKOFF_BASE ** attempt, BACKOFF_MAX)
            log.error(f"Request failed: {e}. Retry {attempt}/{MAX_RETRIES} in {wait}s...")
            time.sleep(wait)

    log.error(f"All {MAX_RETRIES} retries exhausted for: {url}")
    return None

# ---------------------------------------------------------------------------
# Parsing functions
# ---------------------------------------------------------------------------

def build_search_url(neighborhood: str, listing_type: str, lang: str = "ka", page: int = 1) -> str:
    """Build the ss.ge search URL for a given neighborhood, listing type, and language."""
    subdistrict_id = NEIGHBORHOODS.get(neighborhood.lower())
    if subdistrict_id is None:
        raise ValueError(
            f"Unknown neighborhood: '{neighborhood}'. "
            f"Known: {', '.join(sorted(NEIGHBORHOODS.keys()))}"
        )
    base_url = BASE_URLS.get(lang, BASE_URLS["ka"])
    type_slug = LISTING_TYPES.get(lang, LISTING_TYPES["ka"]).get(listing_type.lower(), "qiravdeba")
    return (
        f"{base_url}/{type_slug}"
        f"?cityIdList={CITY_ID}"
        f"&subdistrictIds={subdistrict_id}"
        f"&page={page}"
    )


def extract_listing_urls(html: str) -> list[str]:
    """
    Extract individual listing URLs from the ss.ge search results page.
    Returns a list of absolute URLs.
    """
    soup = BeautifulSoup(html, "html.parser")
    urls = []

    # ss.ge listing links: EN = /en/real-estate/..., KA = /ka/udzravi-qoneba/...
    for link in soup.find_all("a", href=True):
        href = link["href"]
        # Match listing detail pages (they have numeric IDs in both EN and KA URLs)
        if re.search(r"/(real-estate|udzravi-qoneba)/.*\d+", href):
            if href.startswith("/"):
                href = "https://home.ss.ge" + href
            if href not in urls:
                urls.append(href)

    log.info(f"Extracted {len(urls)} listing URLs from search page")
    return urls


def extract_listing_details(html: str, url: str, neighborhood: str, lang: str = "ka") -> dict | None:
    """
    Extract details from an individual listing page.
    Supports both English and Georgian page layouts.
    Returns a dict with listing data or None if parsing fails.
    """
    try:
        soup = BeautifulSoup(html, "html.parser")

        # Title
        title_tag = soup.find("h1") or soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else "უსათაურო" if lang == "ka" else "Untitled"

        # Price — look for common price patterns
        price = None
        currency = "USD"
        price_tag = soup.find(class_=re.compile(r"price", re.I))
        if price_tag:
            price_text = price_tag.get_text(strip=True)
            price_match = re.search(r"[\d,]+\.?\d*", price_text.replace(",", ""))
            if price_match:
                price = float(price_match.group())
            if "₾" in price_text or "GEL" in price_text.upper() or "ლარი" in price_text:
                currency = "GEL"

        # Rooms, area, floor — supports both EN and KA patterns
        rooms = None
        area_sqm = None
        floor = None

        all_text = soup.get_text(" ", strip=True)

        # Rooms: "2 room", "2 bedroom", "2 ოთახი", "2-ოთახიანი"
        rooms_match = re.search(r"(\d+)\s*[-]?\s*(?:room|bedroom|ოთახ)", all_text, re.I)
        if rooms_match:
            rooms = int(rooms_match.group(1))

        # Area extraction — ss.ge shows "1 m² - 25 $" (per-sqm price) before the
        # actual area like "65m²" or "Total area 65 m²", so we must be careful.
        # Strategy: first look for labeled area, then fall back to any 2+ digit m² match.
        area_match = (
            # "Total area 65 m²" / "ფართობი 65 მ²" / "Area 65m²"
            re.search(r"(?:Total\s*area|Area|ფართობი)[:\s]*(\d{2,}(?:\.\d+)?)\s*(?:m²|მ²|sq\.?\s*m|კვ\.?\s*მ|კვმ)", all_text, re.I)
            # "65 m²" / "65m²" — require at least 2 digits to avoid matching "1 m²" from per-sqm price
            or re.search(r"(\d{2,}(?:\.\d+)?)\s*(?:m²|მ²|sq\.?\s*m|კვ\.?\s*მ|კვმ)", all_text, re.I)
        )
        if area_match:
            area_sqm = float(area_match.group(1))
        # Sanity check: no apartment is < 10 sqm
        if area_sqm is not None and area_sqm < 10:
            log.warning(f"Area {area_sqm} sqm seems wrong (< 10), discarding")
            area_sqm = None

        # Floor: "floor: 5/12", "სართული: 5/12", "5/12 სართული"
        floor_match = re.search(r"(?:floor|სართული)[:\s]*(\d+\s*/\s*\d+)", all_text, re.I)
        if not floor_match:
            floor_match = re.search(r"(\d+\s*/\s*\d+)\s*(?:floor|სართული)", all_text, re.I)
        if floor_match:
            floor = floor_match.group(1).replace(" ", "")

        # Description — look for description divs in both languages
        desc_tag = (
            soup.find(class_=re.compile(r"description|აღწერა", re.I))
            or soup.find("div", {"id": re.compile(r"description", re.I)})
        )
        description = desc_tag.get_text(strip=True) if desc_tag else ""

        # Images
        images = []
        for img in soup.find_all("img", src=True):
            src = img["src"]
            if "static" in src or "listing" in src or "property" in src:
                images.append(src)

        return {
            "url": url,
            "title": title,
            "price": price,
            "currency": currency,
            "rooms": rooms,
            "area_sqm": area_sqm,
            "floor": floor,
            "description": description[:2000],  # cap description length
            "neighborhood": neighborhood,
            "lang": lang,
            "images": images[:10],  # cap image count
            "scraped_at": datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        log.error(f"Failed to parse listing {url}: {e}")
        return None

# ---------------------------------------------------------------------------
# Main scraping pipeline
# ---------------------------------------------------------------------------

def scrape_neighborhood(
    neighborhood: str,
    listing_type: str = "rent",
    max_listings: int = 15,
    lang: str = "ka",
) -> list[dict]:
    """
    Full scraping pipeline:
    1. Fetch search results page
    2. Extract listing URLs
    3. Limit to max_listings
    4. Fetch each listing with rate limiting
    5. Parse and return listing details

    lang: "ka" for Georgian (default), "en" for English
    """
    log.info(f"Starting scrape: neighborhood={neighborhood}, type={listing_type}, max={max_listings}, lang={lang}")

    session = requests.Session()
    results = []

    # Step 1: Fetch search page
    search_url = build_search_url(neighborhood, listing_type, lang)
    log.info(f"Fetching search page: {search_url}")
    resp = fetch_with_retry(search_url, session)

    if resp is None:
        log.error("Failed to fetch search results page")
        return []

    # Step 2: Extract listing URLs
    listing_urls = extract_listing_urls(resp.text)

    if not listing_urls:
        log.warning(f"No listing URLs found for {neighborhood}. Page may have changed layout.")
        return []

    # Step 3: Limit
    listing_urls = listing_urls[:max_listings]
    log.info(f"Processing {len(listing_urls)} listings (limited from search results)")

    # Step 4 & 5: Fetch and parse each listing
    for i, url in enumerate(listing_urls, 1):
        log.info(f"[{i}/{len(listing_urls)}] Fetching: {url}")

        # Rate limit
        if i > 1:
            time.sleep(REQUEST_DELAY)

        resp = fetch_with_retry(url, session)
        if resp is None:
            log.warning(f"Skipping listing (fetch failed): {url}")
            continue

        listing = extract_listing_details(resp.text, url, neighborhood, lang)
        if listing:
            results.append(listing)
            log.info(f"  Parsed: {listing['title'][:50]}... | Price: {listing['price']} {listing['currency']}")
        else:
            log.warning(f"  Failed to parse listing: {url}")

    log.info(f"Scraping complete. {len(results)}/{len(listing_urls)} listings successfully parsed.")

    # Step 6: Filter by neighborhood — verify listings actually match
    aliases = NEIGHBORHOOD_ALIASES.get(neighborhood.lower(), [])
    if aliases:
        verified = []
        for listing in results:
            title = listing.get("title", "")
            url_str = listing.get("url", "")
            combined = f"{title} {url_str}".lower()
            if any(alias.lower() in combined for alias in aliases):
                verified.append(listing)
            else:
                log.warning(f"  Filtered out (wrong neighborhood): {title[:60]}... | URL: {url_str}")
        if len(verified) < len(results):
            log.info(f"Neighborhood filter: {len(verified)}/{len(results)} listings confirmed in {neighborhood}")
        results = verified

    return results

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Scrape ss.ge real estate listings")
    parser.add_argument("--neighborhood", required=True, help="Neighborhood name (e.g., vake, saburtalo)")
    parser.add_argument("--type", default="rent", choices=["rent", "sale"], help="Listing type")
    parser.add_argument("--max", type=int, default=15, help="Max listings to fetch")
    parser.add_argument("--lang", default="ka", choices=["en", "ka"], help="Language: en (English) or ka (Georgian, default)")
    parser.add_argument("--output", default=".tmp/listings.json", help="Output JSON path")
    args = parser.parse_args()

    try:
        listings = scrape_neighborhood(args.neighborhood, args.type, args.max, args.lang)
    except ValueError as e:
        log.error(str(e))
        sys.exit(1)

    # Save results
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(listings, f, indent=2, ensure_ascii=False)

    log.info(f"Saved {len(listings)} listings to {output_path}")
    print(json.dumps({"status": "success", "count": len(listings), "output": str(output_path)}))


if __name__ == "__main__":
    main()
