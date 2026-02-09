"""
send_telegram.py — Send messages to Telegram users.

Usage:
    python execution/send_telegram.py --chat-id 123456789 --message "Hello!"
    python execution/send_telegram.py --chat-id 123456789 --message "**Bold text**" --parse-mode MarkdownV2

Inputs:
    --chat-id       Telegram chat ID to send to
    --message       Message text
    --parse-mode    Parse mode: MarkdownV2, HTML, or plain (default: HTML)

Environment:
    TELEGRAM_BOT_TOKEN    Bot token from @BotFather

Error Handling:
    - API errors: retry 3 times
    - Message too long: auto-split into chunks of 4096 chars
    - Rate limit: exponential backoff
"""

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: Missing dependency. Run: pip install requests")
    sys.exit(1)

from dotenv import load_dotenv

# Load environment
ENV_PATH = Path(__file__).parent.parent / ".env"
load_dotenv(ENV_PATH)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
MAX_MESSAGE_LENGTH = 4096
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
        logging.FileHandler(LOG_DIR / "send_telegram.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("send_telegram")

# ---------------------------------------------------------------------------
# Telegram helpers
# ---------------------------------------------------------------------------

def send_message(chat_id: str, text: str, parse_mode: str = "HTML") -> dict | None:
    """
    Send a single message via Telegram Bot API.
    Handles retry and rate limiting.
    """
    payload = {
        "chat_id": chat_id,
        "text": text,
    }
    if parse_mode and parse_mode.lower() != "plain":
        payload["parse_mode"] = parse_mode

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.post(
                f"{TELEGRAM_API}/sendMessage",
                json=payload,
                timeout=10,
            )
            data = resp.json()

            if data.get("ok"):
                log.info(f"Message sent to {chat_id} ({len(text)} chars)")
                return data

            # Rate limited
            if resp.status_code == 429:
                retry_after = data.get("parameters", {}).get("retry_after", BACKOFF_BASE ** attempt)
                log.warning(f"Rate limited. Waiting {retry_after}s...")
                time.sleep(retry_after)
                continue

            # Other API error
            log.error(f"Telegram API error: {data.get('description', 'Unknown error')}")
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE ** attempt)
                continue
            return None

        except requests.RequestException as e:
            log.error(f"Request failed (attempt {attempt}/{MAX_RETRIES}): {e}")
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE ** attempt)
                continue
            return None

    return None


def send_long_message(chat_id: str, text: str, parse_mode: str = "HTML") -> list[dict]:
    """
    Send a message, auto-splitting if it exceeds Telegram's 4096 char limit.
    Returns list of API responses.
    """
    if len(text) <= MAX_MESSAGE_LENGTH:
        result = send_message(chat_id, text, parse_mode)
        return [result] if result else []

    # Split into chunks at paragraph boundaries
    chunks = []
    current_chunk = ""
    for paragraph in text.split("\n\n"):
        if len(current_chunk) + len(paragraph) + 2 > MAX_MESSAGE_LENGTH:
            if current_chunk:
                chunks.append(current_chunk.strip())
            current_chunk = paragraph
        else:
            current_chunk += "\n\n" + paragraph

    if current_chunk.strip():
        chunks.append(current_chunk.strip())

    # If single paragraphs are too long, force-split by character
    final_chunks = []
    for chunk in chunks:
        while len(chunk) > MAX_MESSAGE_LENGTH:
            # Find last space before limit
            split_at = chunk.rfind(" ", 0, MAX_MESSAGE_LENGTH)
            if split_at == -1:
                split_at = MAX_MESSAGE_LENGTH
            final_chunks.append(chunk[:split_at])
            chunk = chunk[split_at:].strip()
        if chunk:
            final_chunks.append(chunk)

    log.info(f"Splitting message into {len(final_chunks)} chunks")
    results = []
    for i, chunk in enumerate(final_chunks, 1):
        log.info(f"  Sending chunk {i}/{len(final_chunks)} ({len(chunk)} chars)")
        result = send_message(chat_id, chunk, parse_mode)
        if result:
            results.append(result)
        time.sleep(0.5)  # Small delay between chunks

    return results

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Send Telegram messages")
    parser.add_argument("--chat-id", required=True, help="Telegram chat ID")
    parser.add_argument("--message", required=True, help="Message text")
    parser.add_argument("--parse-mode", default="HTML", choices=["HTML", "MarkdownV2", "plain"],
                        help="Parse mode (default: HTML)")
    args = parser.parse_args()

    if not BOT_TOKEN:
        log.error("TELEGRAM_BOT_TOKEN not set in .env")
        sys.exit(1)

    results = send_long_message(args.chat_id, args.message, args.parse_mode)
    print(json.dumps({
        "status": "success" if results else "failed",
        "messages_sent": len(results),
    }))


if __name__ == "__main__":
    main()
