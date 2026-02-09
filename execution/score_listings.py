"""
score_listings.py — Calculate quality scores for scraped listings and filter low-quality ones.

Usage:
    python execution/score_listings.py --input .tmp/listings.json --threshold 40 --output .tmp/scored.json

Scoring Algorithm (0-100):
    - Description length > 100 chars:  +20 points
    - Description length > 300 chars:  +20 more points (total 40)
    - Has images:                      +20 points
    - Has price:                       +15 points
    - Has area specified:              +15 points
    - Has rooms specified:             +10 points

Inputs:
    --input       Path to JSON file with listing objects
    --threshold   Minimum score to keep (default: 40)
    --output      Output path for scored listings (default: .tmp/scored.json)

Outputs:
    JSON array with `quality_score` and `quality_tier` added to each listing.
    Listings below threshold are excluded.
"""

import argparse
import json
import logging
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_DIR = Path(__file__).parent.parent / ".tmp"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "score_listings.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("score_listings")

# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def calculate_quality_score(listing: dict) -> int:
    """
    Score a listing 0-100 based on data completeness and quality.
    """
    score = 0

    # Description quality (0-40)
    desc = listing.get("description", "") or ""
    if len(desc) > 300:
        score += 40
    elif len(desc) > 100:
        score += 20

    # Images (0-20)
    images = listing.get("images", []) or []
    if len(images) > 0:
        score += 10
    if len(images) >= 3:
        score += 10

    # Price (0-15)
    if listing.get("price") is not None:
        score += 15

    # Area (0-15)
    if listing.get("area_sqm") is not None:
        score += 15

    # Rooms (0-10)
    if listing.get("rooms") is not None:
        score += 10

    return score


def get_quality_tier(score: int) -> str:
    """Map numeric score to a human-readable quality tier."""
    if score >= 80:
        return "excellent"
    elif score >= 60:
        return "good"
    elif score >= 40:
        return "fair"
    else:
        return "poor"


def score_and_filter(listings: list[dict], threshold: int = 40) -> list[dict]:
    """
    Score all listings, add quality metadata, filter by threshold.
    Returns sorted list (highest score first).
    """
    scored = []
    for listing in listings:
        score = calculate_quality_score(listing)
        listing["quality_score"] = score
        listing["quality_tier"] = get_quality_tier(score)

        if score >= threshold:
            scored.append(listing)
            log.info(f"  KEPT (score={score}, tier={listing['quality_tier']}): {listing.get('url', 'N/A')}")
        else:
            log.info(f"  DROPPED (score={score}): {listing.get('url', 'N/A')}")

    # Sort by score descending
    scored.sort(key=lambda x: x["quality_score"], reverse=True)

    log.info(f"Scoring complete: {len(scored)}/{len(listings)} listings passed threshold ({threshold})")
    return scored

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Score and filter real estate listings")
    parser.add_argument("--input", required=True, help="Path to listings JSON")
    parser.add_argument("--threshold", type=int, default=40, help="Minimum quality score (0-100)")
    parser.add_argument("--output", default=".tmp/scored.json", help="Output path for scored listings")
    args = parser.parse_args()

    # Load listings
    input_path = Path(args.input)
    if not input_path.exists():
        log.error(f"Input file not found: {input_path}")
        sys.exit(1)

    with open(input_path, "r", encoding="utf-8") as f:
        listings = json.load(f)

    log.info(f"Loaded {len(listings)} listings from {input_path}")

    # Score and filter
    scored = score_and_filter(listings, args.threshold)

    # Save results
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(scored, f, indent=2, ensure_ascii=False)

    log.info(f"Saved {len(scored)} scored listings to {output_path}")
    print(json.dumps({
        "status": "success",
        "total": len(listings),
        "passed": len(scored),
        "dropped": len(listings) - len(scored),
        "output": str(output_path),
    }))


if __name__ == "__main__":
    main()
