"""
analyze_price.py — Market price analysis for Tbilisi real estate listings.

Compares a listing's price against hardcoded market benchmarks (Galt & Taggart
Feb 2025) and dynamically scraped comparables, applies adjustment factors, then
uses OpenAI for a nuanced natural-language verdict.

Usage (manual):
    python execution/analyze_price.py --price 800 --area 65 --rooms 3 \
        --neighborhood vake --type rent --condition renovated --floor "5/12"

Usage (from scraped file):
    python execution/analyze_price.py --listing-json .tmp/scored_vake_rent_ka.json --index 0

Outputs JSON:
    {
        "verdict": "BELOW_MARKET",
        "price_per_sqm": 12.3,
        "market_avg_per_sqm": 14.3,
        "market_range": {"low": 11, "high": 17},
        "deviation_percent": -14.0,
        "comparables_count": 8,
        "comparables_avg": 13.8,
        "adjustments_applied": {"condition": "+15%"},
        "analysis": "AI-generated explanation...",
        "neighborhood": "vake",
        "listing_type": "rent"
    }
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from openai import OpenAI
except ImportError:
    print("ERROR: Missing openai. Run: pip install openai")
    sys.exit(1)

from dotenv import load_dotenv

ENV_PATH = Path(__file__).parent.parent / ".env"
load_dotenv(ENV_PATH)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_DIR = Path(__file__).parent.parent / ".tmp"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "analyze_price.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("analyze_price")

# ---------------------------------------------------------------------------
# Market data — Galt & Taggart Feb 2025 + estimates
# Values: USD per sqm  (sale) | USD per sqm per month (rent)
# Each entry: {"low": ..., "avg": ..., "high": ...}
# ---------------------------------------------------------------------------

MARKET_DATA = {
    "sale": {
        "mtatsminda":   {"low": 2200, "avg": 2500, "high": 2900},
        "vake":         {"low": 2100, "avg": 2400, "high": 2700},
        "sololaki":     {"low": 1800, "avg": 2100, "high": 2500},
        "vera":         {"low": 1700, "avg": 2000, "high": 2300},
        "bagebi":       {"low": 1500, "avg": 1800, "high": 2100},
        "chugureti":    {"low": 1400, "avg": 1600, "high": 1800},
        "saburtalo":    {"low": 1350, "avg": 1550, "high": 1750},
        "avlabari":     {"low": 1200, "avg": 1400, "high": 1700},
        "didube":       {"low": 1200, "avg": 1400, "high": 1600},
        "isani":        {"low": 1100, "avg": 1300, "high": 1500},
        "ortachala":    {"low": 1000, "avg": 1200, "high": 1400},
        "nadzaladevi":  {"low": 1000, "avg": 1150, "high": 1350},
        "samgori":      {"low":  950, "avg": 1100, "high": 1250},
        "gldani":       {"low":  950, "avg": 1100, "high": 1250},
        "dighomi":      {"low":  900, "avg": 1050, "high": 1200},
        "vashlijvari":  {"low":  850, "avg": 1000, "high": 1150},
        "varketili":    {"low":  800, "avg":  950, "high": 1100},
        "kukia":        {"low": 1100, "avg": 1300, "high": 1500},
        "nutsubidze":   {"low": 1200, "avg": 1400, "high": 1600},
        "lilo":         {"low":  800, "avg":  950, "high": 1100},
        "vazisubani":   {"low":  900, "avg": 1050, "high": 1200},
        "mukhiani":     {"low":  850, "avg": 1000, "high": 1150},
        "ponichala":    {"low":  750, "avg":  900, "high": 1050},
        "zahesi":       {"low":  800, "avg":  950, "high": 1100},
        "temqa":        {"low":  850, "avg": 1000, "high": 1150},
    },
    "rent": {
        "mtatsminda":   {"low": 12.0, "avg": 15.0, "high": 18.0},
        "vake":         {"low": 11.0, "avg": 14.3, "high": 17.0},
        "sololaki":     {"low": 10.0, "avg": 13.0, "high": 16.0},
        "vera":         {"low":  9.0, "avg": 12.0, "high": 15.0},
        "bagebi":       {"low":  9.0, "avg": 11.5, "high": 14.0},
        "chugureti":    {"low":  8.5, "avg": 10.5, "high": 13.0},
        "saburtalo":    {"low":  8.0, "avg": 11.1, "high": 14.0},
        "avlabari":     {"low":  7.0, "avg":  9.5, "high": 12.0},
        "didube":       {"low":  7.0, "avg":  9.2, "high": 12.0},
        "isani":        {"low":  7.0, "avg":  9.0, "high": 11.0},
        "ortachala":    {"low":  6.0, "avg":  8.0, "high": 10.0},
        "nadzaladevi":  {"low":  6.0, "avg":  7.5, "high":  9.5},
        "samgori":      {"low":  6.0, "avg":  8.5, "high": 11.0},
        "gldani":       {"low":  6.0, "avg":  8.0, "high": 10.0},
        "dighomi":      {"low":  6.0, "avg":  8.5, "high": 10.0},
        "vashlijvari":  {"low":  5.5, "avg":  7.0, "high":  9.0},
        "varketili":    {"low":  5.0, "avg":  6.5, "high":  8.0},
    },
}

# Derive rent data for neighborhoods that only have sale data
for nb, sale_range in MARKET_DATA["sale"].items():
    if nb not in MARKET_DATA["rent"]:
        MARKET_DATA["rent"][nb] = {
            "low":  round(sale_range["low"]  * 0.006, 1),
            "avg":  round(sale_range["avg"]  * 0.006, 1),
            "high": round(sale_range["high"] * 0.006, 1),
        }

# ---------------------------------------------------------------------------
# Adjustment factors
# ---------------------------------------------------------------------------

CONDITION_ADJUSTMENTS = {
    "new_build":     0.20,   # +20%
    "renovated":     0.15,   # +15%
    "cosmetic":      0.05,   # +5%
    "old":          -0.10,   # -10%
    "needs_repair": -0.20,   # -20%
}


def apply_adjustments(
    base_avg: float,
    condition: str | None = None,
    floor: str | None = None,
    rooms: int | None = None,
    area: float | None = None,
) -> tuple[float, dict[str, str]]:
    """
    Apply deterministic adjustment factors to the market average.
    Returns (adjusted_avg, dict of adjustments applied).
    """
    adjusted = base_avg
    applied = {}

    # Condition
    if condition and condition.lower() in CONDITION_ADJUSTMENTS:
        factor = CONDITION_ADJUSTMENTS[condition.lower()]
        adjusted *= (1 + factor)
        applied["condition"] = f"{factor:+.0%}"

    # Floor adjustments
    if floor:
        parts = floor.replace(" ", "").split("/")
        if len(parts) == 2:
            try:
                current_floor = int(parts[0])
                total_floors = int(parts[1])
                if current_floor <= 1:
                    adjusted *= 0.95  # ground/first floor penalty
                    applied["floor"] = "-5%"
                elif current_floor == total_floors:
                    adjusted *= 1.05  # top floor premium (view)
                    applied["floor"] = "+5%"
            except ValueError:
                pass

    # Size adjustment — larger apartments have lower per-sqm
    if area and area > 100:
        adjusted *= 0.95
        applied["large_unit"] = "-5%"

    # Studios command a per-sqm premium
    if rooms is not None and rooms <= 1 and area and area < 40:
        adjusted *= 1.10
        applied["studio_premium"] = "+10%"

    return round(adjusted, 2), applied


# ---------------------------------------------------------------------------
# Simple market prices lookup (no analysis)
# ---------------------------------------------------------------------------

def get_market_prices(neighborhood: str) -> dict:
    """Return rent + sale price ranges for a neighborhood. No analysis, no AI."""
    nb = neighborhood.lower().strip()
    sale_data = MARKET_DATA["sale"].get(nb)
    rent_data = MARKET_DATA["rent"].get(nb)

    if not sale_data:
        all_sale = [v["avg"] for v in MARKET_DATA["sale"].values()]
        avg = round(sum(all_sale) / len(all_sale))
        sale_data = {"low": round(avg * 0.8), "avg": avg, "high": round(avg * 1.2)}

    if not rent_data:
        all_rent = [v["avg"] for v in MARKET_DATA["rent"].values()]
        avg = round(sum(all_rent) / len(all_rent), 1)
        rent_data = {"low": round(avg * 0.8, 1), "avg": avg, "high": round(avg * 1.2, 1)}

    return {
        "neighborhood": nb,
        "rent": rent_data,
        "sale": sale_data,
        "rent_example_60sqm": {
            "low": round(rent_data["low"] * 60),
            "avg": round(rent_data["avg"] * 60),
            "high": round(rent_data["high"] * 60),
        },
        "sale_example_60sqm": {
            "low": round(sale_data["low"] * 60),
            "avg": round(sale_data["avg"] * 60),
            "high": round(sale_data["high"] * 60),
        },
    }


# ---------------------------------------------------------------------------
# Comparables from scraped data
# ---------------------------------------------------------------------------

def get_comparables(
    neighborhood: str,
    listing_type: str,
    rooms: int | None = None,
) -> list[float]:
    """
    Scan .tmp/scored_*.json files for similar listings.
    Returns a list of price-per-sqm values for statistical comparison.
    """
    tmp_dir = Path(__file__).parent.parent / ".tmp"
    comparables = []

    for scored_file in tmp_dir.glob("scored_*.json"):
        try:
            with open(scored_file, "r", encoding="utf-8") as f:
                listings = json.load(f)
            for listing in listings:
                if listing.get("neighborhood", "").lower() != neighborhood.lower():
                    continue
                price = listing.get("price")
                area = listing.get("area_sqm")
                if not price or not area or area <= 0:
                    continue
                if rooms is not None and listing.get("rooms") is not None:
                    if abs(listing["rooms"] - rooms) > 1:
                        continue
                price_sqm = price / area
                # Rental listings have monthly prices (typically <100/sqm)
                # Sale listings have total prices (typically >200/sqm)
                if listing_type == "rent" and price_sqm < 100:
                    comparables.append(round(price_sqm, 2))
                elif listing_type == "sale" and price_sqm > 100:
                    comparables.append(round(price_sqm, 2))
        except Exception as e:
            log.debug(f"Skipping {scored_file}: {e}")

    return comparables


# ---------------------------------------------------------------------------
# Deterministic position calculation
# ---------------------------------------------------------------------------

def calculate_position(
    price_per_sqm: float,
    market_range: dict[str, float],
) -> tuple[str, float]:
    """
    Compare price/sqm against market range.
    Returns (verdict, deviation_percent).
    Verdict: BELOW_MARKET, FAIR_PRICE, ABOVE_MARKET
    """
    avg = market_range["avg"]
    low = market_range["low"]
    high = market_range["high"]
    deviation = ((price_per_sqm - avg) / avg) * 100

    if price_per_sqm < low:
        verdict = "BELOW_MARKET"
    elif price_per_sqm > high:
        verdict = "ABOVE_MARKET"
    elif price_per_sqm < avg * 0.92:
        verdict = "BELOW_MARKET"
    elif price_per_sqm > avg * 1.08:
        verdict = "ABOVE_MARKET"
    else:
        verdict = "FAIR_PRICE"

    return verdict, round(deviation, 1)


# ---------------------------------------------------------------------------
# AI analysis
# ---------------------------------------------------------------------------

ANALYSIS_PROMPT = """You are a Tbilisi real estate price analyst. Write a SHORT verdict (2-3 sentences max).

RULES:
- ONLY discuss data that is provided. If condition/floor/rooms is "N/A" or "unknown", do NOT mention it at all.
- Never say "the condition is unknown" or "the floor is not specified". Just skip those points.
- State the price, how it compares to market, and the verdict. That's it.
- Use specific numbers from the data below.

DATA:
{neighborhood} | {listing_type} | ${price}{price_label} | {area}sqm | ${price_per_sqm}{per_sqm_label}
Market: ${market_avg}{per_sqm_label} (${market_low}-${market_high}) | Deviation: {deviation}%
{extras}
Verdict: {verdict}

Write the ENTIRE response in {language}. Do NOT mix languages. 2-3 sentences only:"""

LANG_MAP = {
    "ka": "Georgian (ქართული)",
    "en": "English",
    "ru": "Russian (Русский)",
}


def ai_analysis(
    listing_data: dict,
    market_context: dict,
    comparables: list[float],
    lang: str = "en",
) -> str:
    """Call OpenAI for a short, factual verdict. 2-3 sentences, no filler."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "AI analysis unavailable (no API key)."

    lt = listing_data.get("listing_type", "rent")
    price_label = "/month" if lt == "rent" else " total"
    per_sqm_label = "/sqm/mo" if lt == "rent" else "/sqm"
    language = LANG_MAP.get(lang, "English")

    # Build extras — only include data points that are actually provided
    extras_parts = []
    condition = listing_data.get("condition")
    if condition and condition != "unknown":
        extras_parts.append(f"Condition: {condition}")
    floor = listing_data.get("floor")
    if floor and floor != "N/A":
        extras_parts.append(f"Floor: {floor}")
    rooms = listing_data.get("rooms")
    if rooms and rooms != "N/A":
        extras_parts.append(f"Rooms: {rooms}")
    comp_avg = round(sum(comparables) / len(comparables), 1) if comparables else None
    if comparables:
        extras_parts.append(f"Comparables: {len(comparables)} found (avg: ${comp_avg}{per_sqm_label})")
    extras = " | ".join(extras_parts) if extras_parts else ""

    prompt = ANALYSIS_PROMPT.format(
        neighborhood=listing_data.get("neighborhood", "unknown"),
        listing_type=lt,
        price=listing_data.get("price", "N/A"),
        price_label=price_label,
        area=listing_data.get("area", "N/A"),
        price_per_sqm=market_context.get("price_per_sqm", "N/A"),
        per_sqm_label=per_sqm_label,
        market_avg=market_context.get("market_avg", "N/A"),
        market_low=market_context.get("market_low", "N/A"),
        market_high=market_context.get("market_high", "N/A"),
        deviation=market_context.get("deviation", "N/A"),
        extras=extras,
        verdict=market_context.get("verdict", "UNKNOWN"),
        language=language,
    )

    try:
        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=300,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        log.error(f"AI analysis failed: {e}")
        return f"AI analysis unavailable: {e}"


# ---------------------------------------------------------------------------
# Main analysis function
# ---------------------------------------------------------------------------

def analyze_listing(
    price: float,
    area: float,
    neighborhood: str,
    listing_type: str = "rent",
    rooms: int | None = None,
    condition: str | None = None,
    floor: str | None = None,
    currency: str = "USD",
    lang: str = "en",
) -> dict:
    """
    Full price analysis pipeline:
    1. Compute price/sqm
    2. Look up market baseline
    3. Find scraped comparables
    4. Apply adjustments
    5. Calculate position (verdict + deviation)
    6. Get AI explanation
    """
    neighborhood_key = neighborhood.lower().strip()
    listing_type_key = listing_type.lower().strip()

    # Handle GEL → USD conversion (approximate: 1 USD ≈ 2.7 GEL as of 2025)
    price_usd = price
    if currency.upper() == "GEL":
        price_usd = round(price / 2.7, 2)

    # Step 1: Price per sqm
    price_per_sqm = round(price_usd / area, 2) if area > 0 else 0

    # Step 2: Market baseline
    type_data = MARKET_DATA.get(listing_type_key, {})
    market_range = type_data.get(neighborhood_key)
    if not market_range:
        # Fall back to city-wide average
        all_avgs = [v["avg"] for v in type_data.values()]
        city_avg = round(sum(all_avgs) / len(all_avgs), 1) if all_avgs else 0
        market_range = {"low": round(city_avg * 0.8, 1), "avg": city_avg, "high": round(city_avg * 1.2, 1)}
        log.warning(f"No market data for '{neighborhood_key}' ({listing_type_key}). Using city average.")

    # Step 3: Comparables
    comparables = get_comparables(neighborhood_key, listing_type_key, rooms)
    comp_avg = round(sum(comparables) / len(comparables), 2) if comparables else None

    # Step 4: Adjustments
    adjusted_avg, adjustments = apply_adjustments(
        market_range["avg"], condition, floor, rooms, area
    )

    # Step 5: Position — compare against adjusted average
    adjusted_range = {
        "low": market_range["low"],
        "avg": adjusted_avg,
        "high": market_range["high"],
    }
    verdict, deviation = calculate_position(price_per_sqm, adjusted_range)

    # Step 6: AI analysis
    listing_data = {
        "neighborhood": neighborhood_key,
        "listing_type": listing_type_key,
        "price": price_usd,
        "area": area,
        "rooms": rooms or "N/A",
        "floor": floor or "N/A",
        "condition": condition or "unknown",
    }
    market_context = {
        "price_per_sqm": price_per_sqm,
        "market_avg": market_range["avg"],
        "market_low": market_range["low"],
        "market_high": market_range["high"],
        "adjusted_avg": adjusted_avg,
        "deviation": deviation,
        "verdict": verdict,
    }
    analysis_text = ai_analysis(listing_data, market_context, comparables, lang=lang)

    result = {
        "verdict": verdict,
        "price_per_sqm": price_per_sqm,
        "market_avg_per_sqm": market_range["avg"],
        "market_range": {"low": market_range["low"], "high": market_range["high"]},
        "adjusted_avg_per_sqm": adjusted_avg,
        "deviation_percent": deviation,
        "comparables_count": len(comparables),
        "comparables_avg": comp_avg,
        "adjustments_applied": adjustments,
        "analysis": analysis_text,
        "neighborhood": neighborhood_key,
        "listing_type": listing_type_key,
        "price": price_usd,
        "area_sqm": area,
        "rooms": rooms,
        "condition": condition,
        "floor": floor,
        "currency_original": currency,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
    }

    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Analyze Tbilisi real estate listing price")

    parser.add_argument("--action", default="analyze", choices=["analyze", "prices"],
                        help="Action: 'prices' for market lookup, 'analyze' for full price analysis")

    # Manual input mode (for analyze)
    parser.add_argument("--price", type=float, help="Listing price (USD or GEL)")
    parser.add_argument("--area", type=float, help="Area in sqm")
    parser.add_argument("--rooms", type=int, help="Number of rooms")
    parser.add_argument("--neighborhood", help="Neighborhood name")
    parser.add_argument("--type", default="rent", choices=["rent", "sale"], help="Listing type")
    parser.add_argument("--condition", help="Condition: new_build, renovated, cosmetic, old, needs_repair")
    parser.add_argument("--floor", help="Floor (e.g., '5/12')")
    parser.add_argument("--currency", default="USD", help="Currency: USD or GEL")
    parser.add_argument("--lang", default="en", choices=["en", "ka", "ru"],
                        help="Output language: en (English), ka (Georgian), ru (Russian)")

    # File input mode (for analyze)
    parser.add_argument("--listing-json", help="Path to JSON file with scraped listings")
    parser.add_argument("--index", type=int, default=0, help="Index of listing in JSON array")

    # Output
    parser.add_argument("--output", default=".tmp/analysis.json", help="Output JSON path")

    args = parser.parse_args()

    # --- Action: prices (simple market data lookup) ---
    if args.action == "prices":
        if not args.neighborhood:
            log.error("--neighborhood required for prices action")
            sys.exit(1)

        result = get_market_prices(args.neighborhood)
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)

        log.info(f"Market prices for {args.neighborhood} -> {output_path}")
        print(json.dumps({"status": "success", "output": str(output_path), "action": "prices"}))
        return

    # --- Action: analyze (full price analysis) ---
    if args.listing_json:
        json_path = Path(args.listing_json)
        if not json_path.exists():
            log.error(f"File not found: {json_path}")
            sys.exit(1)

        with open(json_path, "r", encoding="utf-8") as f:
            listings = json.load(f)

        if isinstance(listings, list) and len(listings) > args.index:
            listing = listings[args.index]
        else:
            log.error(f"Invalid index {args.index} for file with {len(listings) if isinstance(listings, list) else 0} listings")
            sys.exit(1)

        price = listing.get("price")
        area = listing.get("area_sqm")
        if not price or not area:
            log.error("Listing missing price or area_sqm")
            sys.exit(1)

        result = analyze_listing(
            price=float(price),
            area=float(area),
            neighborhood=listing.get("neighborhood", args.neighborhood or "unknown"),
            listing_type=args.type,
            rooms=listing.get("rooms"),
            condition=args.condition,
            floor=listing.get("floor"),
            currency=listing.get("currency", "USD"),
            lang=args.lang,
        )
    else:
        if not args.price or not args.area or not args.neighborhood:
            log.error("Analyze mode requires --price, --area, and --neighborhood")
            sys.exit(1)

        result = analyze_listing(
            price=args.price,
            area=args.area,
            neighborhood=args.neighborhood,
            listing_type=args.type,
            rooms=args.rooms,
            condition=args.condition,
            floor=args.floor,
            currency=args.currency,
            lang=args.lang,
        )

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    log.info(f"Analysis complete: {result['verdict']} ({result['deviation_percent']:+.1f}%) -> {output_path}")
    print(json.dumps({"status": "success", "output": str(output_path), "verdict": result["verdict"]}))


if __name__ == "__main__":
    main()
