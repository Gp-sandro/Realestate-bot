"""
telegram_bot.py — Main Telegram bot that orchestrates the full agentic workflow.

This is the "brain" — it receives Telegram messages and decides which tools to call.
Instead of n8n's rigid IF-branching, this uses an OpenAI-powered AI Agent that has
access to all tools (scrape, score, generate, sheets, send) and decides autonomously.

Usage:
    python execution/telegram_bot.py

Environment:
    TELEGRAM_BOT_TOKEN    Bot token from @BotFather
    OPENAI_API_KEY        OpenAI API key for the AI Agent
    GOOGLE_SHEETS_ID      Spreadsheet ID for data storage

Architecture:
    Telegram Message
      → AI Agent (OpenAI function calling)
        → Tools:
          - scrape_neighborhood(neighborhood, type, max)
          - score_listings(listings_json_path)
          - generate_content(property_text)
          - save_to_sheets(data_path, sheet_name)
          - send_telegram(chat_id, message)
      → Reply to user

This replaces the 28-node n8n workflow with a single agentic entry point.
"""

import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    import requests
    from openai import OpenAI
except ImportError:
    print("ERROR: Missing dependencies. Run: pip install requests openai python-dotenv")
    sys.exit(1)

from dotenv import load_dotenv

# Load environment
ENV_PATH = Path(__file__).parent.parent / ".env"
load_dotenv(ENV_PATH)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
TELEGRAM_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
PROJECT_ROOT = Path(__file__).parent.parent
EXECUTION_DIR = Path(__file__).parent

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_DIR = PROJECT_ROOT / ".tmp"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "telegram_bot.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("telegram_bot")

# ---------------------------------------------------------------------------
# Tool definitions for OpenAI function calling
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "scrape_neighborhood",
            "description": "Scrape real estate listings from ss.ge for a given Tbilisi neighborhood. Returns scored listings saved to a JSON file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "neighborhood": {
                        "type": "string",
                        "description": "Neighborhood name (e.g., vake, saburtalo, vera, mtatsminda, old_tbilisi, didube, sololaki, isani, samgori)",
                    },
                    "listing_type": {
                        "type": "string",
                        "enum": ["rent", "sale"],
                        "description": "Type of listing to search for",
                    },
                    "max_listings": {
                        "type": "integer",
                        "description": "Maximum number of listings to scrape (default: 15)",
                    },
                    "lang": {
                        "type": "string",
                        "enum": ["ka", "en"],
                        "description": "Language for scraping: ka (Georgian, default) or en (English)",
                    },
                },
                "required": ["neighborhood"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_content",
            "description": "Generate multilingual real estate descriptions (EN/KA/RU) and social media captions for a property.",
            "parameters": {
                "type": "object",
                "properties": {
                    "property_text": {
                        "type": "string",
                        "description": "Property details text to generate content for",
                    },
                },
                "required": ["property_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_to_sheets",
            "description": "Save scraped/generated data to Google Sheets. Handles deduplication automatically.",
            "parameters": {
                "type": "object",
                "properties": {
                    "data_path": {
                        "type": "string",
                        "description": "Path to JSON file with data to save",
                    },
                    "sheet_name": {
                        "type": "string",
                        "description": "Sheet/tab name (e.g., Scraped_Examples, Content_Output)",
                    },
                },
                "required": ["data_path", "sheet_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_from_sheets",
            "description": "Read existing data from a Google Sheets tab.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sheet_name": {
                        "type": "string",
                        "description": "Sheet/tab name to read from",
                    },
                },
                "required": ["sheet_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "extract_keywords",
            "description": "Extract high-performing SEO keywords from scraped listings. Analyzes titles, descriptions, and metadata to identify keywords that help listings rank better and attract more clicks on ss.ge. Keywords accumulate over time.",
            "parameters": {
                "type": "object",
                "properties": {
                    "listings_path": {
                        "type": "string",
                        "description": "Path to JSON file with scraped/scored listings (e.g., .tmp/scored_vake_rent_ka.json)",
                    },
                    "neighborhood": {
                        "type": "string",
                        "description": "Neighborhood name (used for output file naming)",
                    },
                },
                "required": ["listings_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_price",
            "description": "Analyze whether a real estate listing's price is fair, below, or above market value for Tbilisi. Compares against market benchmarks and scraped comparables, then provides a detailed AI verdict.",
            "parameters": {
                "type": "object",
                "properties": {
                    "price": {
                        "type": "number",
                        "description": "Listing price (e.g., 800 for $800/month rent, or 120000 for $120,000 sale)",
                    },
                    "area_sqm": {
                        "type": "number",
                        "description": "Area in square meters",
                    },
                    "neighborhood": {
                        "type": "string",
                        "description": "Neighborhood name (e.g., vake, saburtalo, vera, didube)",
                    },
                    "listing_type": {
                        "type": "string",
                        "enum": ["rent", "sale"],
                        "description": "Type of listing",
                    },
                    "rooms": {
                        "type": "integer",
                        "description": "Number of rooms (optional, improves accuracy)",
                    },
                    "condition": {
                        "type": "string",
                        "enum": ["new_build", "renovated", "cosmetic", "old", "needs_repair"],
                        "description": "Property condition (optional, affects price adjustment)",
                    },
                    "floor": {
                        "type": "string",
                        "description": "Floor info e.g. '5/12' (optional, affects price adjustment)",
                    },
                    "currency": {
                        "type": "string",
                        "enum": ["USD", "GEL"],
                        "description": "Price currency (default: USD)",
                    },
                    "lang": {
                        "type": "string",
                        "enum": ["en", "ka", "ru"],
                        "description": "Language for the analysis output. Detect from user's message: ka for Georgian, ru for Russian, en for English.",
                    },
                },
                "required": ["price", "area_sqm", "neighborhood", "listing_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_market_prices",
            "description": "Get current market price ranges (rent AND sale) for a Tbilisi neighborhood. Returns price per sqm ranges and example prices for a 60sqm apartment. Use this for general price questions — NOT for analyzing a specific listing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "neighborhood": {
                        "type": "string",
                        "description": "Neighborhood name (e.g., vake, saburtalo, vera, didube)",
                    },
                },
                "required": ["neighborhood"],
            },
        },
    },
]

SYSTEM_PROMPT = """You are a Real Estate Assistant bot for Tbilisi, Georgia.

═══ CAPABILITIES ═══

1. SCRAPE — find apartments on ss.ge
   Tool: scrape_neighborhood(neighborhood, listing_type, max_listings, lang)

2. EXTRACT KEYWORDS — analyze listings for SEO keywords (auto-runs after scrape)
   Tool: extract_keywords(listings_path, neighborhood)

3. GENERATE CONTENT — create multilingual listing descriptions
   Tool: generate_content(property_text)

4. SAVE TO SHEETS — store data in Google Sheets
   Tool: save_to_sheets(data_path, sheet_name)

5. READ SHEETS — retrieve saved data
   Tool: read_from_sheets(sheet_name)

6. GET MARKET PRICES — look up rent + sale price ranges for a neighborhood
   Tool: get_market_prices(neighborhood)
   Returns both rent and sale price ranges (low/avg/high per sqm) + example prices for 60sqm.
   Use for: "What's the average price?", "How much does rent cost?", "Compare neighborhoods"

7. ANALYZE PRICE — evaluate if a SPECIFIC price is fair, below, or above market
   Tool: analyze_price(price, area_sqm, neighborhood, listing_type, rooms?, condition?, floor?, currency?)
   Use ONLY when user provides a specific price AND area AND asks if it's fair/good/cheap/expensive.

═══ ROUTING RULES (CRITICAL — follow these exactly) ═══

"What's the price in Vake?" / "Average price in Saburtalo?" / "How much is rent in Didube?"
  → get_market_prices — just return the price ranges, nothing else

"Is $800/month for 65sqm in Vake fair?" / "Analyze this price" / "Is $120,000 for 80sqm good?"
  → analyze_price — returns verdict + short analysis (user MUST provide price + area + neighborhood)

"Compare prices between Vake and Saburtalo"
  → get_market_prices for each neighborhood, then present side by side

"Find apartments in Vake" / "Scrape Saburtalo" / "Show me listings"
  → scrape_neighborhood

"Generate a description for..." / "Write a listing for..."
  → generate_content

NEVER call scrape_neighborhood for price questions. NEVER call analyze_price for general price questions.

═══ LANGUAGE RULES ═══

- Detect the user's language from their message.
- Respond in the SAME language the user writes in.
- For generated content: present all 3 language versions (KA, EN, RU).
- Your headers, labels, and commentary must be in the user's language.

═══ RESPONSE TEMPLATES (use these consistently) ═══

MARKET PRICES (from get_market_prices):
-------
📊 [Neighborhood]

🏠 Rent ($/sqm/month):
  Low: $[low] | Average: $[avg] | High: $[high]
  60sqm: $[low*60]-$[high*60]/month

🏗️ Sale ($/sqm):
  Low: $[low] | Average: $[avg] | High: $[high]
  60sqm: $[low*60]-$[high*60]
-------

PRICE ANALYSIS (from analyze_price):
-------
📊 [neighborhood] — [type]

💰 $[price] for [area]sqm = $[price_per_sqm]/sqm
📈 Market: $[low]-$[high]/sqm (avg: $[avg])
📍 Deviation: [+/-X%]
🏷️ Verdict: [BELOW MARKET ✅ / FAIR PRICE ⚖️ / ABOVE MARKET ⚠️]

[paste analysis text from tool]
-------

SCRAPE RESULTS:
-------
📍 [Neighborhood] — [type] — [count] listings

1. [Title]
   💰 [price] [currency] | 🏠 [rooms]BR [area]sqm | Floor: [floor]
   ⭐ [score]/100 | 🔗 [url]

2. ...
-------

CRITICAL: Copy tool output EXACTLY. Do NOT rewrite, paraphrase, or add disclaimers.
"""

# ---------------------------------------------------------------------------
# Direct Telegram helpers (no subprocess overhead)
# ---------------------------------------------------------------------------

def _send_chunk(chat_id: str, text: str, parse_mode: str = "HTML"):
    """Send a single Telegram message chunk via direct HTTP."""
    payload = {"chat_id": chat_id, "text": text}
    if parse_mode and parse_mode.lower() != "plain":
        payload["parse_mode"] = parse_mode
    try:
        resp = requests.post(f"{TELEGRAM_API}/sendMessage", json=payload, timeout=10)
        data = resp.json()
        if not data.get("ok"):
            log.warning(f"Telegram send error: {data.get('description', 'Unknown')}")
    except Exception as e:
        log.error(f"Failed to send message: {e}")


def send_direct(chat_id: str, text: str, parse_mode: str = "HTML"):
    """Send a Telegram message directly (no subprocess). Auto-splits messages > 4096 chars."""
    MAX_LEN = 4096
    if len(text) <= MAX_LEN:
        _send_chunk(chat_id, text, parse_mode)
        return
    # Split at paragraph boundaries
    chunks = []
    current = ""
    for para in text.split("\n\n"):
        if len(current) + len(para) + 2 > MAX_LEN:
            if current:
                chunks.append(current.strip())
            current = para
        else:
            current = (current + "\n\n" + para) if current else para
    if current.strip():
        chunks.append(current.strip())
    for chunk in chunks:
        _send_chunk(chat_id, chunk, parse_mode)
        time.sleep(0.3)


def send_typing_action(chat_id: str):
    """Send a typing indicator to Telegram (shows for ~5 seconds)."""
    try:
        requests.post(
            f"{TELEGRAM_API}/sendChatAction",
            json={"chat_id": chat_id, "action": "typing"},
            timeout=5,
        )
    except Exception:
        pass


def keep_typing(chat_id: str, stop_event: threading.Event):
    """Send typing action every 4 seconds until stop_event is set."""
    while not stop_event.is_set():
        send_typing_action(chat_id)
        stop_event.wait(4)


def run_in_background(fn, *args, **kwargs):
    """Run a function in a daemon background thread. Fire-and-forget."""
    t = threading.Thread(target=fn, args=args, kwargs=kwargs, daemon=True)
    t.start()


# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------

def run_script(script_name: str, args: list[str]) -> str:
    """Run an execution script and return its stdout output."""
    script_path = EXECUTION_DIR / script_name
    cmd = [sys.executable, str(script_path)] + args

    log.info(f"Running: {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,  # 5 minute timeout
            cwd=str(PROJECT_ROOT),
        )
        if result.returncode != 0:
            log.error(f"Script failed: {result.stderr}")
            return json.dumps({"status": "error", "error": result.stderr[:500]})
        return result.stdout
    except subprocess.TimeoutExpired:
        log.error(f"Script timed out: {script_name}")
        return json.dumps({"status": "error", "error": "Script timed out after 5 minutes"})
    except Exception as e:
        log.error(f"Failed to run script: {e}")
        return json.dumps({"status": "error", "error": str(e)})


def detect_language(text: str) -> str:
    """Detect user language from message text. Returns 'ka', 'ru', or 'en'."""
    georgian_chars = sum(1 for c in text if '\u10A0' <= c <= '\u10FF' or '\u2D00' <= c <= '\u2D2F')
    russian_chars = sum(1 for c in text if '\u0400' <= c <= '\u04FF')
    if georgian_chars > 2:
        return "ka"
    if russian_chars > 2:
        return "ru"
    return "en"


# Stores detected language and chat_id for the current message being processed
_current_user_lang = "en"
_current_chat_id: str | None = None


def read_json_file(path: str) -> dict | list | None:
    """Read and parse a JSON file. Returns None on failure."""
    try:
        file_path = PROJECT_ROOT / path
        if file_path.exists():
            with open(file_path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        log.warning(f"Failed to read JSON file {path}: {e}")
    return None


def format_listings_summary(listings: list[dict]) -> str:
    """Format scored listings into a readable summary for the agent."""
    if not listings:
        return "No listings found."
    lines = [f"Found {len(listings)} listings:\n"]
    for i, L in enumerate(listings, 1):
        title = L.get("title", "Untitled")
        price = L.get("price", "N/A")
        currency = L.get("currency", "USD")
        rooms = L.get("rooms", "N/A")
        area = L.get("area_sqm", "N/A")
        floor = L.get("floor", "N/A")
        score = L.get("quality_score", "N/A")
        url = L.get("url", "")
        lines.append(
            f"{i}. {title}\n"
            f"   Price: {price} {currency} | Rooms: {rooms} | Area: {area} sqm | Floor: {floor}\n"
            f"   Quality: {score}/100 | URL: {url}"
        )
    return "\n".join(lines)


def format_generated_content(content_list: list[dict]) -> str:
    """Format generated content into a complete string with all language versions."""
    if not content_list:
        return "Content generation returned no results."
    parts = []
    for item in content_list:
        # Titles
        title_en = item.get("title_en", "")
        title_ka = item.get("title_ka", "")
        if title_en or title_ka:
            parts.append(f"=== {title_ka or title_en} ===\n")
        else:
            parts.append("=== GENERATED LISTING ===\n")

        if item.get("content_en"):
            parts.append(f"--- ENGLISH ---\n{item['content_en']}\n")
        if item.get("content_ka"):
            parts.append(f"--- GEORGIAN (ქართული) ---\n{item['content_ka']}\n")
        if item.get("content_ru"):
            parts.append(f"--- RUSSIAN (Русский) ---\n{item['content_ru']}\n")
    return "\n".join(parts)


def execute_tool(tool_name: str, arguments: dict) -> str:
    """Execute a tool call and return the result as a string."""

    if tool_name == "scrape_neighborhood":
        neighborhood = arguments["neighborhood"]
        listing_type = arguments.get("listing_type", "rent")
        max_listings = arguments.get("max_listings", 15)
        lang = arguments.get("lang", "ka")
        output_path = f".tmp/listings_{neighborhood}_{listing_type}_{lang}.json"

        # Immediate feedback — scraping takes 30-60s, user needs to know
        if _current_chat_id:
            send_direct(
                _current_chat_id,
                f"🔍 Searching {neighborhood.title()} ({listing_type})... ~30-60s"
            )

        # Step 1: Scrape
        run_script("scrape_ssge.py", [
            "--neighborhood", neighborhood,
            "--type", listing_type,
            "--max", str(max_listings),
            "--lang", lang,
            "--output", output_path,
        ])

        # Step 2: Score
        scored_path = f".tmp/scored_{neighborhood}_{listing_type}_{lang}.json"
        run_script("score_listings.py", [
            "--input", output_path,
            "--output", scored_path,
        ])

        # Read results immediately before launching background tasks
        scored_data = read_json_file(scored_path)

        # Steps 3 & 4: Keywords + Sheets — run in background, don't block response
        keywords_path = f".tmp/keywords_{neighborhood}.json"

        def _post_scrape_tasks(sp=scored_path, kp=keywords_path):
            run_script("extract_keywords.py", ["--input", sp, "--output", kp])
            r = run_script("sheets_manager.py", [
                "--action", "append",
                "--sheet", "Scraped_Listings",
                "--data-type", "listings",
                "--input", sp,
            ])
            log.info(f"Background: keywords extracted, Scraped_Listings saved. {r.strip()}")

        run_in_background(_post_scrape_tasks)

        if scored_data:
            summary = format_listings_summary(scored_data)
            return (
                f"Scraping complete for {neighborhood} ({listing_type}).\n"
                f"Scored listings file: {scored_path}\n\n"
                f"{summary}"
            )
        else:
            return json.dumps({"status": "error", "error": f"Scraping returned no results for {neighborhood}"})

    elif tool_name == "extract_keywords":
        listings_path = arguments["listings_path"]
        neighborhood = arguments.get("neighborhood", "unknown")
        keywords_output = f".tmp/keywords_{neighborhood}.json"
        run_script("extract_keywords.py", [
            "--input", listings_path,
            "--output", keywords_output,
        ])

        # Read back keyword summary
        kw_data = read_json_file(keywords_output)
        if kw_data:
            kw = kw_data.get("keywords", {})
            total = sum(len(v) for v in kw.values())
            return (
                f"Extracted {total} keywords for {neighborhood}.\n"
                f"Categories: SEO({len(kw.get('seo', []))}), "
                f"Amenities({len(kw.get('amenities', []))}), "
                f"Location({len(kw.get('location', []))}), "
                f"Emotional({len(kw.get('emotional', []))}), "
                f"Price/Value({len(kw.get('price_value', []))})\n"
                f"Saved to: {keywords_output}"
            )
        return json.dumps({"status": "success", "output": keywords_output})

    elif tool_name == "generate_content":
        property_text = arguments["property_text"]
        content_output = ".tmp/content_latest.json"
        # Look for keywords files to boost content generation
        keywords_args = []
        keywords_dir = PROJECT_ROOT / ".tmp"
        keyword_files = sorted(keywords_dir.glob("keywords_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if keyword_files:
            keywords_args = ["--keywords", str(keyword_files[0])]
            log.info(f"Using keywords from: {keyword_files[0]}")

        run_script("generate_content.py", [
            "--input", property_text,
            "--output", content_output,
        ] + keywords_args)

        # Read back the FULL generated content so the agent can present it
        content_data = read_json_file(content_output)
        if content_data:
            # Auto-save in background — don't block the response
            def _save_content(co=content_output):
                r = run_script("sheets_manager.py", [
                    "--action", "append",
                    "--sheet", "Generated_Listings",
                    "--data-type", "content",
                    "--input", co,
                ])
                log.info(f"Background: Generated_Listings saved. {r.strip()}")

            run_in_background(_save_content)
            return format_generated_content(content_data)
        else:
            return json.dumps({"status": "error", "error": "Content generation failed — no output file produced"})

    elif tool_name == "save_to_sheets":
        data_path = arguments["data_path"]
        sheet_name = arguments["sheet_name"]
        return run_script("sheets_manager.py", [
            "--action", "append",
            "--sheet", sheet_name,
            "--input", data_path,
        ])

    elif tool_name == "read_from_sheets":
        sheet_name = arguments["sheet_name"]
        output_path = f".tmp/sheet_{sheet_name}.json"
        result = run_script("sheets_manager.py", [
            "--action", "read",
            "--sheet", sheet_name,
            "--output", output_path,
        ])

        # Read back sheet data so the agent can present it
        sheet_data = read_json_file(output_path)
        if sheet_data and isinstance(sheet_data, list) and len(sheet_data) > 0:
            return f"Read {len(sheet_data)} rows from '{sheet_name}':\n{json.dumps(sheet_data[:20], indent=2, ensure_ascii=False)}"
        return result

    elif tool_name == "analyze_price":
        price = arguments["price"]
        area_sqm = arguments["area_sqm"]
        neighborhood = arguments["neighborhood"]
        listing_type = arguments.get("listing_type", "rent")
        rooms = arguments.get("rooms")
        condition = arguments.get("condition")
        floor = arguments.get("floor")
        currency = arguments.get("currency", "USD")
        lang = _current_user_lang  # always use detected language, not AI's guess

        analysis_output = ".tmp/analysis_latest.json"
        cli_args = [
            "--price", str(price),
            "--area", str(area_sqm),
            "--neighborhood", neighborhood,
            "--type", listing_type,
            "--currency", currency,
            "--lang", lang,
            "--output", analysis_output,
        ]
        if rooms is not None:
            cli_args += ["--rooms", str(rooms)]
        if condition:
            cli_args += ["--condition", condition]
        if floor:
            cli_args += ["--floor", floor]

        run_script("analyze_price.py", cli_args)

        # Read back the analysis result
        analysis_data = read_json_file(analysis_output)
        if analysis_data:
            # Auto-save in background — don't block the response
            def _save_analysis(ao=analysis_output):
                r = run_script("sheets_manager.py", [
                    "--action", "append",
                    "--sheet", "Market_Analysis",
                    "--data-type", "market_analysis",
                    "--input", ao,
                ])
                log.info(f"Background: Market_Analysis saved. {r.strip()}")

            run_in_background(_save_analysis)

            # Format for the agent
            v = analysis_data
            per_sqm_label = "/sqm/mo" if listing_type == "rent" else "/sqm"
            price_label = "/month" if listing_type == "rent" else " total"
            return (
                f"Price Analysis for {neighborhood} ({listing_type}):\n"
                f"Listing: ${price} {currency}{price_label} for {area_sqm}sqm = ${v['price_per_sqm']}{per_sqm_label}\n"
                f"Market average: ${v['market_avg_per_sqm']}{per_sqm_label} "
                f"(range: ${v['market_range']['low']}-${v['market_range']['high']})\n"
                f"Adjusted average: ${v['adjusted_avg_per_sqm']}{per_sqm_label}\n"
                f"Deviation: {v['deviation_percent']:+.1f}% from adjusted average\n"
                f"Comparables found: {v['comparables_count']}"
                + (f" (avg: ${v['comparables_avg']}{per_sqm_label})" if v['comparables_avg'] else "") + "\n"
                f"Adjustments: {v['adjustments_applied'] if v['adjustments_applied'] else 'none'}\n"
                f"Verdict: {v['verdict']}\n\n"
                f"Analysis:\n{v['analysis']}"
            )
        else:
            return json.dumps({"status": "error", "error": "Price analysis failed — no output produced"})

    elif tool_name == "get_market_prices":
        neighborhood = arguments["neighborhood"]
        prices_output = ".tmp/market_prices_latest.json"

        run_script("analyze_price.py", [
            "--action", "prices",
            "--neighborhood", neighborhood,
            "--output", prices_output,
        ])

        prices_data = read_json_file(prices_output)
        if prices_data:
            r = prices_data["rent"]
            s = prices_data["sale"]
            re60 = prices_data["rent_example_60sqm"]
            se60 = prices_data["sale_example_60sqm"]
            return (
                f"Market Prices for {neighborhood.title()}:\n\n"
                f"RENT ($/sqm/month):\n"
                f"  Low: ${r['low']} | Average: ${r['avg']} | High: ${r['high']}\n"
                f"  60sqm example: ${re60['low']}-${re60['high']}/month (avg: ${re60['avg']})\n\n"
                f"SALE ($/sqm):\n"
                f"  Low: ${s['low']} | Average: ${s['avg']} | High: ${s['high']}\n"
                f"  60sqm example: ${se60['low']}-${se60['high']} (avg: ${se60['avg']})"
            )
        else:
            return json.dumps({"status": "error", "error": f"No market data found for {neighborhood}"})

    else:
        return json.dumps({"status": "error", "error": f"Unknown tool: {tool_name}"})

# ---------------------------------------------------------------------------
# AI Agent
# ---------------------------------------------------------------------------

def process_message_with_agent(user_message: str, chat_id: str) -> str:
    """
    Process a user message through the OpenAI AI Agent with function calling.
    Returns the final text response to send to the user.
    """
    global _current_user_lang, _current_chat_id
    _current_user_lang = detect_language(user_message)
    _current_chat_id = chat_id
    log.info(f"Detected language: {_current_user_lang}")

    client = OpenAI(api_key=OPENAI_API_KEY)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message},
    ]

    # Loop for multi-step tool use
    max_iterations = 5
    for iteration in range(max_iterations):
        log.info(f"Agent iteration {iteration + 1}/{max_iterations}")

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
        )

        message = response.choices[0].message

        # If the model wants to call tools
        if message.tool_calls:
            messages.append(message)

            for tool_call in message.tool_calls:
                tool_name = tool_call.function.name
                arguments = json.loads(tool_call.function.arguments)
                log.info(f"Tool call: {tool_name}({arguments})")

                # Execute the tool
                result = execute_tool(tool_name, arguments)

                # Add tool result to conversation
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": result,
                })

            continue  # Let the model process tool results

        # No tool calls — return the text response
        return message.content or "I processed your request but have no text response."

    return "I've completed the maximum number of steps. Please check the results."

# ---------------------------------------------------------------------------
# Telegram polling
# ---------------------------------------------------------------------------

def get_updates(offset: int = 0) -> list[dict]:
    """Poll Telegram for new messages."""
    try:
        resp = requests.get(
            f"{TELEGRAM_API}/getUpdates",
            params={"offset": offset, "timeout": 30},
            timeout=35,
        )
        data = resp.json()
        if data.get("ok"):
            return data.get("result", [])
        else:
            log.warning(f"Telegram API error: {data.get('description', 'Unknown')}")
            time.sleep(5)
    except Exception as e:
        log.error(f"Failed to get updates: {e}")
        time.sleep(10)  # Wait before retrying on network errors
    return []


def send_reply(chat_id: str, text: str):
    """Send a reply message via Telegram (direct HTTP, no subprocess)."""
    send_direct(str(chat_id), text, parse_mode="HTML")


def main():
    """Main polling loop."""
    if not BOT_TOKEN:
        log.error("TELEGRAM_BOT_TOKEN not set in .env")
        sys.exit(1)
    if not OPENAI_API_KEY:
        log.error("OPENAI_API_KEY not set in .env")
        sys.exit(1)

    log.info("Bot started. Listening for messages...")
    offset = 0

    while True:
        try:
            updates = get_updates(offset)

            for update in updates:
                offset = update["update_id"] + 1
                message = update.get("message", {})
                text = message.get("text", "")
                chat_id = message.get("chat", {}).get("id")

                if not text or not chat_id:
                    continue

                log.info(f"Received from {chat_id}: {text[:100]}")

                # Start typing indicator immediately — user sees feedback within ~100ms
                stop_typing = threading.Event()
                run_in_background(keep_typing, str(chat_id), stop_typing)

                # Process through AI Agent
                try:
                    response = process_message_with_agent(text, str(chat_id))
                    send_reply(chat_id, response)
                except Exception as e:
                    log.error(f"Agent error: {e}")
                    send_reply(chat_id, "Sorry, an error occurred while processing your request. Please try again.")
                finally:
                    stop_typing.set()  # Stop typing indicator

        except KeyboardInterrupt:
            log.info("Bot stopped by user")
            break
        except Exception as e:
            log.error(f"Polling error: {e}")
            time.sleep(5)


if __name__ == "__main__":
    main()
