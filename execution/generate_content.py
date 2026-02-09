"""
generate_content.py — Generate multilingual real estate listing descriptions in ss.ge style.

Produces factual, structured listing descriptions that match the format used on
ss.ge (Georgia's largest real estate platform). Uses extracted keywords and
patterns from actual scraped listings to ensure the output reads like a real
listing, not marketing copy.

Usage:
    python execution/generate_content.py --input "2BR apt in Vake, 800 USD, 65sqm"
    python execution/generate_content.py --input .tmp/scored.json --batch
    python execution/generate_content.py --input "..." --keywords .tmp/keywords_vake.json

Inputs:
    --input    Raw property text OR path to JSON file with listings (with --batch)
    --batch    Process a JSON array of listings
    --model    OpenAI model to use (default: gpt-4o-mini)
    --keywords Path to keywords JSON (from extract_keywords.py) for SEO + patterns
    --output   Output path (default: .tmp/content.json)

Outputs:
    JSON with generated content per listing:
    {
        "title_en": "For Rent: 2-Room Apartment in Vake",
        "title_ka": "ქირავდება 2 ოთახიანი ბინა ვაკეში",
        "content_en": "...",
        "content_ka": "...",
        "content_ru": "..."
    }

Error Handling:
    - OpenAI API errors: retry 2 times (paid tokens — conservative)
    - Rate limits: exponential backoff
    - Budget guard: logs token usage per call
"""

import argparse
import json
import logging
import os
import sys
import time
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

SYSTEM_PROMPT = """You write real estate listing descriptions for ss.ge — Georgia's largest property platform.

YOUR WRITING STYLE:
- Factual and concise. NO marketing fluff, NO "Discover this charming...", NO "Don't miss out!".
- Write like a real property listing, not an advertisement.
- State facts: what the property IS, what it HAS, where it IS located.
- Keep each description 80-150 words. Short paragraphs or bullet points.

STRUCTURE (follow this order):
1. Property type, transaction type, location
2. Room count, total area (sqm), floor / total floors
3. Renovation status and condition (new, euro-renovation, cosmetic, old)
4. What's included: furniture, appliances, heating type
5. Building details: elevator, parking, security
6. Nearby: metro, parks, schools, shops, landmarks
7. Availability and price

TITLE FORMAT:
- Georgian: "[ქირავდება/იყიდება] [N] ოთახიანი ბინა [უბანში/ზე]"
- English: "For [Rent/Sale]: [N]-Room Apartment in [Neighborhood]"

LANGUAGE RULES:
- content_ka: Write natively in Georgian. Use real Georgian real-estate terminology. Do NOT translate from English — write as a Georgian speaker would.
- content_en: Write in clear English for the international market.
- content_ru: Write in Russian for the Russian-speaking market.

ONLY mention features that are stated or clearly implied in the input. Do NOT invent amenities.

Always output as valid JSON with these keys:
{
    "title_en": "...",
    "title_ka": "...",
    "content_en": "...",
    "content_ka": "...",
    "content_ru": "..."
}"""

KEYWORD_BOOST_TEMPLATE = """

═══ DATA FROM REAL SS.GE LISTINGS ═══

The following keywords and patterns were extracted from actual high-performing listings
on ss.ge for this neighborhood. Use them as your vocabulary and structural guide.

AMENITY TERMS (use when relevant to the property):
{amenities}

LOCATION TERMS (use the ones that apply):
{location}

DESCRIPTIVE TERMS (natural, not forced):
{emotional}

GEORGIAN TERMS (use in content_ka):
{ka_hints}

{patterns_section}"""

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_DIR = Path(__file__).parent.parent / ".tmp"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "generate_content.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("generate_content")

# ---------------------------------------------------------------------------
# Keyword loading
# ---------------------------------------------------------------------------

def load_keywords(keywords_path: str | Path | None) -> str:
    """
    Load a keywords JSON file and format it as an addendum for the system prompt.
    Includes both keywords AND listing patterns (structure/tone guidance).
    Returns an empty string if no keywords file is provided or loading fails.
    """
    if not keywords_path:
        return ""
    kw_path = Path(keywords_path)
    if not kw_path.exists():
        log.warning(f"Keywords file not found: {kw_path} — generating without keywords")
        return ""
    try:
        with open(kw_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        kw = data.get("keywords", {})
        hints = data.get("language_hints", {})
        patterns = data.get("listing_patterns", {})

        # Build patterns section if available
        patterns_section = ""
        if patterns:
            parts = ["LISTING PATTERNS (follow these closely):"]
            if patterns.get("title_format_ka"):
                parts.append(f"  Title (KA): {patterns['title_format_ka']}")
            if patterns.get("title_format_en"):
                parts.append(f"  Title (EN): {patterns['title_format_en']}")
            if patterns.get("tone"):
                parts.append(f"  Tone: {patterns['tone']}")
            if patterns.get("description_structure"):
                struct = patterns["description_structure"]
                if isinstance(struct, list):
                    parts.append("  Description order: " + " → ".join(struct))
            if patterns.get("example_description_ka"):
                parts.append(f"\n  EXAMPLE (KA style to mimic):\n  {patterns['example_description_ka']}")
            if patterns.get("example_description_en"):
                parts.append(f"\n  EXAMPLE (EN style to mimic):\n  {patterns['example_description_en']}")
            patterns_section = "\n".join(parts)

        return KEYWORD_BOOST_TEMPLATE.format(
            amenities=", ".join(kw.get("amenities", [])[:15]),
            location=", ".join(kw.get("location", [])[:15]),
            emotional=", ".join(kw.get("emotional", [])[:15]),
            ka_hints=", ".join(hints.get("ka", [])[:15]),
            patterns_section=patterns_section,
        )
    except Exception as e:
        log.warning(f"Failed to load keywords from {kw_path}: {e}")
        return ""


# ---------------------------------------------------------------------------
# OpenAI helpers
# ---------------------------------------------------------------------------

def generate_for_listing(client: OpenAI, listing_text: str, model: str, keyword_addendum: str = "") -> dict | None:
    """
    Call OpenAI to generate content for a single listing.
    Returns parsed JSON dict or None on failure.
    keyword_addendum is an optional string appended to the system prompt with SEO keywords.
    """
    system_msg = SYSTEM_PROMPT + keyword_addendum
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": listing_text},
                ],
                temperature=0.4,
                response_format={"type": "json_object"},
            )

            # Log token usage
            usage = response.usage
            log.info(f"  Tokens — prompt: {usage.prompt_tokens}, completion: {usage.completion_tokens}, total: {usage.total_tokens}")

            # Parse response
            raw = response.choices[0].message.content
            return json.loads(raw)

        except json.JSONDecodeError as e:
            log.error(f"  Failed to parse OpenAI response as JSON: {e}")
            return None

        except Exception as e:
            wait = BACKOFF_BASE ** attempt
            log.warning(f"  OpenAI error (attempt {attempt}/{MAX_RETRIES}): {e}. Retrying in {wait}s...")
            time.sleep(wait)

    log.error(f"  All {MAX_RETRIES} retries exhausted for content generation")
    return None


def listing_to_text(listing: dict) -> str:
    """Convert a listing dict into a readable text prompt for the AI."""
    parts = []
    if listing.get("title"):
        parts.append(f"Title: {listing['title']}")
    if listing.get("neighborhood"):
        parts.append(f"Neighborhood: {listing['neighborhood'].title()}, Tbilisi")
    if listing.get("price") is not None:
        parts.append(f"Price: {listing['price']} {listing.get('currency', 'USD')}")
    if listing.get("rooms") is not None:
        parts.append(f"Rooms: {listing['rooms']}")
    if listing.get("area_sqm") is not None:
        parts.append(f"Area: {listing['area_sqm']} sqm")
    if listing.get("floor"):
        parts.append(f"Floor: {listing['floor']}")
    if listing.get("description"):
        parts.append(f"Description: {listing['description'][:500]}")
    return "\n".join(parts)

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Generate real estate content with OpenAI")
    parser.add_argument("--input", required=True, help="Property text or JSON file path (with --batch)")
    parser.add_argument("--batch", action="store_true", help="Process JSON array of listings")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"OpenAI model (default: {DEFAULT_MODEL})")
    parser.add_argument("--keywords", default=None, help="Path to keywords JSON from extract_keywords.py (boosts SEO)")
    parser.add_argument("--output", default=".tmp/content.json", help="Output JSON path")
    args = parser.parse_args()

    if not OPENAI_API_KEY:
        log.error("OPENAI_API_KEY not set in .env")
        sys.exit(1)

    client = OpenAI(api_key=OPENAI_API_KEY)
    keyword_addendum = load_keywords(args.keywords)
    if keyword_addendum:
        log.info(f"Loaded SEO keywords from {args.keywords}")
    results = []

    if args.batch:
        # Process a JSON file of listings
        input_path = Path(args.input)
        if not input_path.exists():
            log.error(f"Input file not found: {input_path}")
            sys.exit(1)

        with open(input_path, "r", encoding="utf-8") as f:
            listings = json.load(f)

        log.info(f"Processing {len(listings)} listings in batch mode")

        for i, listing in enumerate(listings, 1):
            log.info(f"[{i}/{len(listings)}] Generating content for: {listing.get('url', 'N/A')}")
            prompt = listing_to_text(listing)
            content = generate_for_listing(client, prompt, args.model, keyword_addendum)

            if content:
                content["listing_url"] = listing.get("url", "")
                content["listing_title"] = listing.get("title", "")
                results.append(content)
            else:
                log.warning(f"  Skipping listing — content generation failed")

    else:
        # Process a single text input
        log.info("Generating content for single input")
        content = generate_for_listing(client, args.input, args.model, keyword_addendum)
        if content:
            results.append(content)

    # Save results
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    log.info(f"Generated content for {len(results)} listings -> {output_path}")
    print(json.dumps({"status": "success", "count": len(results), "output": str(output_path)}))


if __name__ == "__main__":
    main()
