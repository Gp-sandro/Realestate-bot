"""
extract_keywords.py — Extract high-performing keywords from scraped listings using OpenAI.

Analyzes scraped listing data (titles, descriptions, URLs, metadata) to identify
keywords and phrases that perform well on ss.ge. Keywords accumulate over time —
each extraction merges with previously saved keywords, increasing frequency counts.

Usage:
    python execution/extract_keywords.py --input .tmp/scored_vake_rent_ka.json
    python execution/extract_keywords.py --input .tmp/scored_vake_rent_ka.json --output .tmp/keywords_vake.json

Inputs:
    --input     Path to JSON file with scraped/scored listings
    --output    Output path for keywords JSON (default: .tmp/keywords_{neighborhood}.json)

Outputs:
    JSON file with categorized keywords, frequency counts, and language hints:
    {
        "neighborhood": "vake",
        "extracted_at": "2026-02-07T...",
        "total_listings_analyzed": 15,
        "keywords": {
            "seo": ["apartment for rent vake", ...],
            "amenities": ["renovated", "balcony", ...],
            "location": ["near vake park", ...],
            "emotional": ["cozy", "spacious", ...],
            "price_value": ["affordable", ...]
        },
        "top_phrases": ["2-bedroom renovated apartment in Vake", ...],
        "language_hints": {
            "ka": ["ახალი რემონტი", ...],
            "en": ["newly renovated", ...]
        }
    }

Error Handling:
    - OpenAI API errors: retry 2 times with exponential backoff
    - Empty/missing data: graceful fallback with structural keyword extraction
    - Merge conflicts: frequency-based deduplication
"""

import argparse
import json
import logging
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

try:
    from openai import OpenAI
except ImportError:
    print("ERROR: Missing dependency. Run: pip install openai")
    sys.exit(1)

from dotenv import load_dotenv

# Load environment variables
ENV_PATH = Path(__file__).parent.parent / ".env"
load_dotenv(ENV_PATH)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
DEFAULT_MODEL = "gpt-4o-mini"
MAX_RETRIES = 2
BACKOFF_BASE = 3

EXTRACTION_PROMPT = """You are an expert SEO analyst for the Tbilisi, Georgia real estate market (ss.ge).

Analyze the following batch of real estate listings scraped from ss.ge. Your job is TWO things:

A) Extract keywords that help listings perform well.
B) Identify the STRUCTURAL PATTERNS of how these listings are written — title format, description structure, tone, common phrasing.

═══ PART A: KEYWORDS ═══

For each category, provide 10-20 keywords/phrases. Include BOTH English and Georgian (ქართული) terms.

1. **seo** — Search-optimized keywords for ss.ge and Google
2. **amenities** — Property features: renovation, balcony, parking, heating, furniture, etc.
3. **location** — Neighborhood terms, landmarks, transport, nearby places
4. **emotional** — Descriptive words: cozy, spacious, bright, modern, etc.
5. **price_value** — Value terms: affordable, negotiable, premium, etc.

Also provide:
- **top_phrases**: 5-10 real listing title examples (exactly as they appear on ss.ge)
- **language_hints**: Split keywords into "ka" (Georgian) and "en" (English) groups

═══ PART B: LISTING PATTERNS ═══

Study the titles, URLs, and any descriptions. Identify:

1. **title_format_ka** — The exact pattern for Georgian titles (e.g., "[ქირავდება/იყიდება] [N] ოთახიანი ბინა [უბანში/ზე]")
2. **title_format_en** — The exact pattern for English titles (e.g., "For Rent [N]-Room Apartment in [Neighborhood]")
3. **description_structure** — Ordered list of what a good ss.ge description contains, in order (e.g., ["property type and transaction", "room count and area", "floor and building info", "renovation/condition", "included amenities", "heating type", "nearby landmarks/transport", "availability"])
4. **tone** — Description of the writing tone (e.g., "factual, concise, no marketing fluff, feature-focused")
5. **example_description_ka** — Write one realistic example Georgian description (50-100 words) mimicking the actual ss.ge style for a 2-room apartment
6. **example_description_en** — Same example in English

Output as valid JSON:
{
    "keywords": {
        "seo": [...],
        "amenities": [...],
        "location": [...],
        "emotional": [...],
        "price_value": [...]
    },
    "top_phrases": [...],
    "language_hints": {
        "ka": [...],
        "en": [...]
    },
    "listing_patterns": {
        "title_format_ka": "...",
        "title_format_en": "...",
        "description_structure": ["...", "..."],
        "tone": "...",
        "example_description_ka": "...",
        "example_description_en": "..."
    }
}"""

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_DIR = Path(__file__).parent.parent / ".tmp"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "extract_keywords.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("extract_keywords")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def listings_to_analysis_text(listings: list[dict]) -> str:
    """Convert a batch of listings into a compact text summary for the AI to analyze."""
    parts = []
    for i, listing in enumerate(listings, 1):
        entry = [f"--- Listing {i} ---"]
        if listing.get("title"):
            entry.append(f"Title: {listing['title']}")
        if listing.get("url"):
            entry.append(f"URL: {listing['url']}")
        if listing.get("neighborhood"):
            entry.append(f"Neighborhood: {listing['neighborhood']}")
        if listing.get("price") is not None:
            entry.append(f"Price: {listing['price']} {listing.get('currency', 'USD')}")
        if listing.get("rooms") is not None:
            entry.append(f"Rooms: {listing['rooms']}")
        if listing.get("area_sqm") is not None:
            entry.append(f"Area: {listing['area_sqm']} sqm")
        if listing.get("floor"):
            entry.append(f"Floor: {listing['floor']}")
        if listing.get("description"):
            entry.append(f"Description: {listing['description'][:500]}")
        if listing.get("quality_score") is not None:
            entry.append(f"Quality Score: {listing['quality_score']}")
        if listing.get("lang"):
            entry.append(f"Language: {listing['lang']}")
        parts.append("\n".join(entry))
    return "\n\n".join(parts)


def extract_structural_keywords(listings: list[dict]) -> dict:
    """
    Fallback: extract basic keywords from listing structure without AI.
    Used if OpenAI call fails.
    """
    title_words = Counter()
    neighborhoods = Counter()
    price_ranges = []
    room_counts = Counter()

    for listing in listings:
        # Title words
        title = listing.get("title", "")
        # Split on whitespace and common punctuation
        words = re.findall(r"[\w\u10A0-\u10FF]+", title, re.UNICODE)
        for word in words:
            if len(word) > 2:  # skip very short words
                title_words[word.lower()] += 1

        # Neighborhoods
        nb = listing.get("neighborhood", "")
        if nb:
            neighborhoods[nb.lower()] += 1

        # Price ranges
        price = listing.get("price")
        if price:
            price_ranges.append(price)

        # Room counts
        rooms = listing.get("rooms")
        if rooms:
            room_counts[str(rooms)] += 1

    # Build basic keyword sets from frequency data
    top_title_words = [w for w, _ in title_words.most_common(20)]

    return {
        "keywords": {
            "seo": top_title_words[:10],
            "amenities": [],
            "location": list(neighborhoods.keys()),
            "emotional": [],
            "price_value": [],
        },
        "top_phrases": [],
        "language_hints": {"ka": [], "en": []},
        "listing_patterns": {
            "title_format_ka": "[ქირავდება/იყიდება] [N] ოთახიანი ბინა [უბანში]",
            "title_format_en": "For [Rent/Sale]: [N]-Room Apartment in [Neighborhood]",
            "description_structure": [
                "property type and transaction",
                "room count and total area",
                "floor and building details",
                "renovation status and condition",
                "included amenities and furniture",
                "heating and utilities",
                "nearby landmarks and transport",
                "availability and contact",
            ],
            "tone": "factual, concise, feature-focused, no marketing fluff",
            "example_description_ka": "",
            "example_description_en": "",
        },
    }


def extract_keywords_with_ai(
    client: OpenAI, listings: list[dict], model: str
) -> dict | None:
    """
    Call OpenAI to extract keywords from a batch of listings.
    Returns parsed JSON dict or None on failure.
    """
    analysis_text = listings_to_analysis_text(listings)

    user_message = (
        f"Here are {len(listings)} real estate listings from ss.ge in Tbilisi, Georgia.\n"
        f"Analyze them and extract high-performing keywords.\n\n"
        f"{analysis_text}"
    )

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": EXTRACTION_PROMPT},
                    {"role": "user", "content": user_message},
                ],
                temperature=0.5,
                response_format={"type": "json_object"},
            )

            # Log token usage
            usage = response.usage
            log.info(
                f"  Tokens — prompt: {usage.prompt_tokens}, "
                f"completion: {usage.completion_tokens}, "
                f"total: {usage.total_tokens}"
            )

            raw = response.choices[0].message.content
            return json.loads(raw)

        except json.JSONDecodeError as e:
            log.error(f"  Failed to parse OpenAI response as JSON: {e}")
            return None

        except Exception as e:
            wait = BACKOFF_BASE ** attempt
            log.warning(
                f"  OpenAI error (attempt {attempt}/{MAX_RETRIES}): {e}. "
                f"Retrying in {wait}s..."
            )
            time.sleep(wait)

    log.error(f"  All {MAX_RETRIES} retries exhausted for keyword extraction")
    return None


def merge_keywords(existing: dict, new_data: dict) -> dict:
    """
    Merge new keyword extraction results into an existing keywords file.
    Combines keyword lists (deduplicates) and updates metadata.
    """
    if not existing:
        return new_data

    merged = dict(existing)

    # Merge keyword categories
    existing_kw = existing.get("keywords", {})
    new_kw = new_data.get("keywords", {})

    merged_kw = {}
    for category in ("seo", "amenities", "location", "emotional", "price_value"):
        existing_list = existing_kw.get(category, [])
        new_list = new_kw.get(category, [])
        # Deduplicate while preserving order (new items first for freshness)
        seen = set()
        combined = []
        for kw in new_list + existing_list:
            kw_lower = kw.lower().strip()
            if kw_lower not in seen:
                seen.add(kw_lower)
                combined.append(kw)
        merged_kw[category] = combined
    merged["keywords"] = merged_kw

    # Merge top_phrases
    existing_phrases = existing.get("top_phrases", [])
    new_phrases = new_data.get("top_phrases", [])
    seen_phrases = set()
    combined_phrases = []
    for phrase in new_phrases + existing_phrases:
        p_lower = phrase.lower().strip()
        if p_lower not in seen_phrases:
            seen_phrases.add(p_lower)
            combined_phrases.append(phrase)
    merged["top_phrases"] = combined_phrases[:20]  # cap at 20

    # Merge language_hints
    existing_hints = existing.get("language_hints", {})
    new_hints = new_data.get("language_hints", {})
    merged_hints = {}
    for lang in ("ka", "en"):
        existing_lang = existing_hints.get(lang, [])
        new_lang = new_hints.get(lang, [])
        seen_lang = set()
        combined_lang = []
        for kw in new_lang + existing_lang:
            kw_lower = kw.lower().strip()
            if kw_lower not in seen_lang:
                seen_lang.add(kw_lower)
                combined_lang.append(kw)
        merged_hints[lang] = combined_lang
    merged["language_hints"] = merged_hints

    # Merge listing_patterns — latest extraction wins (most up-to-date structure)
    new_patterns = new_data.get("listing_patterns")
    if new_patterns:
        merged["listing_patterns"] = new_patterns

    # Update metadata
    merged["extracted_at"] = new_data.get("extracted_at", merged.get("extracted_at"))
    prev_count = existing.get("total_listings_analyzed", 0)
    new_count = new_data.get("total_listings_analyzed", 0)
    merged["total_listings_analyzed"] = prev_count + new_count

    return merged


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(
        description="Extract high-performing keywords from scraped real estate listings"
    )
    parser.add_argument(
        "--input",
        required=True,
        help="Path to JSON file with scraped/scored listings",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output path for keywords JSON (default: .tmp/keywords_{neighborhood}.json)",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"OpenAI model (default: {DEFAULT_MODEL})",
    )
    args = parser.parse_args()

    if not OPENAI_API_KEY:
        log.error("OPENAI_API_KEY not set in .env")
        sys.exit(1)

    # Load listings
    input_path = Path(args.input)
    if not input_path.exists():
        log.error(f"Input file not found: {input_path}")
        sys.exit(1)

    with open(input_path, "r", encoding="utf-8") as f:
        listings = json.load(f)

    if not listings:
        log.error("No listings in input file")
        sys.exit(1)

    log.info(f"Loaded {len(listings)} listings from {input_path}")

    # Determine neighborhood from listings
    neighborhood = listings[0].get("neighborhood", "unknown")

    # Determine output path
    if args.output:
        output_path = Path(args.output)
    else:
        output_path = LOG_DIR / f"keywords_{neighborhood}.json"

    # Extract keywords with AI
    client = OpenAI(api_key=OPENAI_API_KEY)
    log.info(f"Extracting keywords with AI ({args.model})...")

    ai_result = extract_keywords_with_ai(client, listings, args.model)

    if ai_result is None:
        log.warning("AI extraction failed. Falling back to structural extraction.")
        ai_result = extract_structural_keywords(listings)

    # Add metadata
    ai_result["neighborhood"] = neighborhood
    ai_result["extracted_at"] = datetime.now(timezone.utc).isoformat()
    ai_result["total_listings_analyzed"] = len(listings)

    # Merge with existing keywords if output file already exists
    if output_path.exists():
        log.info(f"Merging with existing keywords at {output_path}")
        with open(output_path, "r", encoding="utf-8") as f:
            existing = json.load(f)
        ai_result = merge_keywords(existing, ai_result)
        log.info(
            f"Merged — total listings analyzed over time: "
            f"{ai_result['total_listings_analyzed']}"
        )

    # Save results
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(ai_result, f, indent=2, ensure_ascii=False)

    # Summary
    kw = ai_result.get("keywords", {})
    total_keywords = sum(len(v) for v in kw.values())
    log.info(
        f"Extracted {total_keywords} keywords across "
        f"{len(kw)} categories -> {output_path}"
    )

    print(
        json.dumps(
            {
                "status": "success",
                "neighborhood": neighborhood,
                "total_keywords": total_keywords,
                "categories": {cat: len(words) for cat, words in kw.items()},
                "output": str(output_path),
            }
        )
    )


if __name__ == "__main__":
    main()
