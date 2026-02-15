"""
sheets_manager.py — Read/write data to Google Sheets with deduplication.

Usage:
    python execution/sheets_manager.py --action append --sheet Scraped_Examples --input .tmp/scored.json
    python execution/sheets_manager.py --action read --sheet Scraped_Examples --output .tmp/existing.json
    python execution/sheets_manager.py --action check_duplicates --sheet Scraped_Examples --urls .tmp/urls.txt

Actions:
    append              Append rows to a Google Sheet (with dedup check)
    read                Read all rows from a sheet
    check_duplicates    Check which URLs already exist in the sheet
    track_usage         Append a usage tracking row (date, user, input, output)

Inputs:
    --action    Action to perform
    --sheet     Sheet/tab name (default: Sheet1)
    --input     Path to JSON data for append
    --output    Output path for read action
    --urls      File with URLs to check (one per line)

Environment:
    GOOGLE_SHEETS_ID        Spreadsheet ID
    GOOGLE_CREDENTIALS_PATH Path to credentials.json (default: credentials.json)

Error Handling:
    - API errors: retry 3 times with exponential backoff
    - Sheet not found: create it automatically
    - Quota exceeded: wait and retry
    - Fallback: save to .tmp/fallback.json if all retries fail
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    import google.auth.exceptions
except ImportError:
    print("ERROR: Missing dependencies. Run: pip install google-auth google-auth-oauthlib google-api-python-client")
    sys.exit(1)

from dotenv import load_dotenv

# Load environment
ENV_PATH = Path(__file__).parent.parent / ".env"
load_dotenv(ENV_PATH)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
SPREADSHEET_ID = os.getenv("GOOGLE_SHEETS_ID")
CREDENTIALS_PATH = Path(os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials.json"))
TOKEN_PATH = Path(__file__).parent.parent / "token.json"
MAX_RETRIES = 3
BACKOFF_BASE = 2

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOG_DIR = Path(__file__).parent.parent / ".tmp"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "sheets_manager.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("sheets_manager")

# ---------------------------------------------------------------------------
# Google Auth
# ---------------------------------------------------------------------------

def get_sheets_service():
    """Authenticate and return the Google Sheets API service."""
    creds = None

    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_PATH.exists():
                log.error(f"credentials.json not found at {CREDENTIALS_PATH}")
                sys.exit(1)
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())

    return build("sheets", "v4", credentials=creds)

# ---------------------------------------------------------------------------
# Sheet operations
# ---------------------------------------------------------------------------

def retry_api_call(func, *args, **kwargs):
    """Execute a Sheets API call with retry logic."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            wait = BACKOFF_BASE ** attempt
            log.warning(f"API error (attempt {attempt}/{MAX_RETRIES}): {e}. Retrying in {wait}s...")
            time.sleep(wait)

    log.error(f"All {MAX_RETRIES} retries exhausted")
    return None


def ensure_sheet_exists(service, sheet_name: str):
    """Create a sheet/tab if it doesn't already exist in the spreadsheet."""
    try:
        meta = service.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute()
        existing = [s["properties"]["title"] for s in meta.get("sheets", [])]
        if sheet_name not in existing:
            log.info(f"Tab '{sheet_name}' not found. Creating it...")
            service.spreadsheets().batchUpdate(
                spreadsheetId=SPREADSHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": sheet_name}}}]},
            ).execute()
            log.info(f"Created tab '{sheet_name}'")
    except Exception as e:
        log.warning(f"Could not ensure sheet exists: {e}")


def read_sheet(service, sheet_name: str) -> list[list[str]]:
    """Read all data from a sheet. Returns list of rows (each row is a list of cell values)."""
    ensure_sheet_exists(service, sheet_name)
    result = retry_api_call(
        service.spreadsheets().values().get(
            spreadsheetId=SPREADSHEET_ID,
            range=f"{sheet_name}!A:Z",
        ).execute
    )
    if result is None:
        return []
    return result.get("values", [])


def append_rows(service, sheet_name: str, rows: list[list]) -> int:
    """Append rows to a sheet. Returns number of rows appended."""
    if not rows:
        return 0

    result = retry_api_call(
        service.spreadsheets().values().append(
            spreadsheetId=SPREADSHEET_ID,
            range=f"{sheet_name}!A:Z",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": rows},
        ).execute
    )

    if result is None:
        # Fallback: save to local file
        fallback_path = LOG_DIR / "fallback.json"
        with open(fallback_path, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, ensure_ascii=False)
        log.error(f"Failed to append to Google Sheets. Data saved to {fallback_path}")
        return 0

    updates = result.get("updates", {})
    count = updates.get("updatedRows", len(rows))
    log.info(f"Appended {count} rows to {sheet_name}")
    return count


def get_existing_urls(service, sheet_name: str, url_column: int = 0) -> set:
    """Get all existing URLs from a sheet (for deduplication)."""
    data = read_sheet(service, sheet_name)
    urls = set()
    for row in data[1:]:  # skip header
        if len(row) > url_column:
            urls.add(row[url_column])
    return urls


def listings_to_rows(listings: list[dict]) -> tuple[list[str], list[list]]:
    """Convert scraped listing dicts to sheet rows. Returns (header, rows)."""
    header = [
        "URL", "Title", "Neighborhood", "Price", "Currency",
        "Rooms", "Area (sqm)", "Floor", "Quality Score", "Quality Tier",
        "Description", "Scraped At"
    ]
    rows = []
    for L in listings:
        rows.append([
            L.get("url", ""),
            L.get("title", ""),
            L.get("neighborhood", ""),
            str(L.get("price", "")),
            L.get("currency", ""),
            str(L.get("rooms", "")),
            str(L.get("area_sqm", "")),
            L.get("floor", ""),
            str(L.get("quality_score", "")),
            L.get("quality_tier", ""),
            L.get("description", "")[:500],  # truncate for sheets
            L.get("scraped_at", ""),
        ])
    return header, rows


def content_to_rows(content_items: list[dict]) -> tuple[list[str], list[list]]:
    """Convert generated content dicts to sheet rows. Returns (header, rows)."""
    header = [
        "Title (EN)", "Title (KA)",
        "Content (EN)", "Content (KA)", "Content (RU)",
        "Generated At"
    ]
    rows = []
    now = datetime.now(timezone.utc).isoformat()
    for item in content_items:
        rows.append([
            item.get("title_en", ""),
            item.get("title_ka", ""),
            item.get("content_en", "")[:2000],
            item.get("content_ka", "")[:2000],
            item.get("content_ru", "")[:2000],
            now,
        ])
    return header, rows


def analysis_to_rows(analysis_items: list[dict]) -> tuple[list[str], list[list]]:
    """Convert price analysis dicts to sheet rows. Returns (header, rows)."""
    header = [
        "Neighborhood", "Type", "Price (USD)", "Area (sqm)", "$/sqm",
        "Market Avg $/sqm", "Market Low", "Market High",
        "Deviation %", "Verdict", "Rooms", "Condition", "Floor",
        "Comparables", "Analysis", "Analyzed At"
    ]
    rows = []
    for item in analysis_items:
        mr = item.get("market_range", {})
        rows.append([
            item.get("neighborhood", ""),
            item.get("listing_type", ""),
            str(item.get("price", "")),
            str(item.get("area_sqm", "")),
            str(item.get("price_per_sqm", "")),
            str(item.get("market_avg_per_sqm", "")),
            str(mr.get("low", "")),
            str(mr.get("high", "")),
            str(item.get("deviation_percent", "")),
            item.get("verdict", ""),
            str(item.get("rooms", "")),
            item.get("condition", ""),
            item.get("floor", ""),
            str(item.get("comparables_count", 0)),
            item.get("analysis", "")[:1000],
            item.get("analyzed_at", ""),
        ])
    return header, rows


def data_to_rows(data: list[dict], data_type: str = "listings") -> tuple[list[str], list[list]]:
    """Route to the correct row converter based on data type."""
    if data_type == "content":
        return content_to_rows(data)
    if data_type == "market_analysis":
        return analysis_to_rows(data)
    return listings_to_rows(data)

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Google Sheets manager for real estate data")
    parser.add_argument("--action", required=True, choices=["append", "read", "check_duplicates", "track_usage"])
    parser.add_argument("--sheet", default="Sheet1", help="Sheet/tab name")
    parser.add_argument("--input", help="Input JSON path (for append)")
    parser.add_argument("--data-type", default="listings", choices=["listings", "content", "market_analysis"],
                        help="Data format: listings (scraped), content (generated), or market_analysis")
    parser.add_argument("--output", default=".tmp/sheet_data.json", help="Output path (for read)")
    parser.add_argument("--urls", help="File with URLs to check (for check_duplicates)")
    # track_usage fields
    parser.add_argument("--user", help="User identifier (for track_usage)")
    parser.add_argument("--raw-input", help="Raw input text (for track_usage)")
    parser.add_argument("--final-output", help="Final output text (for track_usage)")
    args = parser.parse_args()

    if not SPREADSHEET_ID:
        log.error("GOOGLE_SHEETS_ID not set in .env")
        sys.exit(1)

    service = get_sheets_service()

    if args.action == "read":
        data = read_sheet(service, args.sheet)
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        log.info(f"Read {len(data)} rows from {args.sheet} -> {output_path}")
        print(json.dumps({"status": "success", "rows": len(data), "output": str(output_path)}))

    elif args.action == "append":
        if not args.input:
            log.error("--input required for append action")
            sys.exit(1)

        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)

        # Ensure data is a list (single-item inputs like analysis results get wrapped)
        if isinstance(data, dict):
            data = [data]

        # Deduplication (only for listings which have URLs)
        dupes = 0
        if args.data_type == "listings":
            existing_urls = get_existing_urls(service, args.sheet)
            new_data = [L for L in data if L.get("url") not in existing_urls]
            dupes = len(data) - len(new_data)
            if dupes > 0:
                log.info(f"Deduplication: {dupes} already exist, {len(new_data)} new")
        else:
            new_data = data  # content doesn't dedup by URL

        if not new_data:
            log.info("No new data to append")
            print(json.dumps({"status": "success", "appended": 0, "duplicates": dupes}))
            return

        header, rows = data_to_rows(new_data, args.data_type)

        # Check if sheet has a header
        existing_data = read_sheet(service, args.sheet)
        if not existing_data:
            rows = [header] + rows  # Add header if sheet is empty

        count = append_rows(service, args.sheet, rows)
        print(json.dumps({"status": "success", "appended": count, "duplicates": dupes}))

    elif args.action == "check_duplicates":
        if not args.urls:
            log.error("--urls required for check_duplicates action")
            sys.exit(1)

        with open(args.urls, "r") as f:
            urls_to_check = [line.strip() for line in f if line.strip()]

        existing = get_existing_urls(service, args.sheet)
        new_urls = [u for u in urls_to_check if u not in existing]
        dupe_urls = [u for u in urls_to_check if u in existing]

        print(json.dumps({
            "status": "success",
            "total": len(urls_to_check),
            "new": len(new_urls),
            "duplicates": len(dupe_urls),
            "new_urls": new_urls,
        }))

    elif args.action == "track_usage":
        row = [[
            datetime.now(timezone.utc).isoformat(),
            args.user or "unknown",
            (args.raw_input or "")[:500],
            (args.final_output or "")[:500],
        ]]
        count = append_rows(service, args.sheet, row)
        print(json.dumps({"status": "success", "tracked": count}))


if __name__ == "__main__":
    main()
