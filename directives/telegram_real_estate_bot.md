# Directive: Telegram Real Estate Bot (ss.ge)

> Replaces the legacy n8n "My Workflow 2" with a deterministic, self-annealing agentic system.

## Goal

Run a Telegram bot that:
1. Receives messages from users via Telegram
2. Scrapes rental/sale listings from **ss.ge** (Georgian real estate) for a given neighborhood
3. Uses an OpenAI-powered AI Agent to generate multilingual property descriptions & social media captions
4. Saves all data to Google Sheets
5. Replies to the user via Telegram with results

## Current Workflow Analysis (n8n "My Workflow 2")

### Nodes (28 total)
| # | Node Name | Type | Purpose |
|---|-----------|------|---------|
| 1 | Telegram Trigger | telegramTrigger | Entry — listens for messages |
| 2 | Check if Command | if | Routes: command vs. chat vs. welcome |
| 3 | Send Welcome Message | telegram | Greets new/unrecognized users |
| 4 | Check if Scrape Command | if | Detects `/scrape` command |
| 5 | Parse Neighborhood from Command | code | Extracts neighborhood/subdistrictId |
| 6 | Validate Input Length | filter | Rejects too-short/too-long input |
| 7 | Send Error Message | telegram | Tells user about validation errors |
| 8 | Code in JavaScript | code | Pre-processes input for AI Agent |
| 9 | AI Agent | langchain.agent | OpenAI-powered real estate copywriter |
| 10 | OpenAI Chat Model | langchain.lmChatOpenAi | LLM backing the AI Agent |
| 11 | Prepare Data for Sheets | set | Maps AI output to sheet columns |
| 12 | Add Usage Tracking Fields | set | Adds date, user, metadata |
| 13 | Save to Google Sheets | googleSheets | Appends row (Date, Raw Input, Final Output) |
| 14 | Reply to User | telegram | Sends AI-generated content back |
| 15 | Send Scraping Start Message | telegram | "Scraping started..." notification |
| 16 | Fetch ss.ge Search Results | httpRequest | GET search page for neighborhood |
| 17 | Send Scraping Error Message | telegram | Error if search fails |
| 18 | Extract Listing URLs | html | Parses listing URLs from search HTML |
| 19 | Limit to 15 Listings | limit | Caps at 15 listings per scrape |
| 20 | Split Listing URLs | splitOut | Fans out URLs to individual items |
| 21 | Rate Limit Delay | wait | Pause between requests to avoid blocks |
| 22 | Fetch Individual Listing | httpRequest | GET each listing page |
| 23 | Extract Listing Details | html | Parses price, rooms, area, description |
| 24 | Calculate Quality Score | code | Scores listing quality (description length, photos, etc.) |
| 25 | Filter Quality Descriptions | filter | Removes low-quality listings |
| 26 | Prepare for Google Sheets | set | Maps scraped data to sheet columns |
| 27 | Save to Scraped_Examples Sheet | googleSheets | Appends to Scraped_Examples tab |
| 28 | Send Success Message | telegram | "Done! X listings saved" |

### Flow Diagram
```
Telegram Trigger
  └─> Check if Command
       ├─ [welcome] ──> Send Welcome Message
       ├─ [chat] ──> Validate Input Length
       │    ├─ [invalid] ──> Send Error Message
       │    └─ [valid] ──> Code in JS ──> AI Agent (+ OpenAI Model)
       │         └─> Prepare Data ──> Add Tracking ──> Save to Sheets ──> Reply to User
       └─ [scrape] ──> Check if Scrape Command
            └─> Parse Neighborhood ──> Send Start Message ──> Fetch ss.ge
                 ├─ [error] ──> Send Scraping Error Message
                 └─ [success] ──> Extract URLs ──> Limit 15 ──> Split URLs
                      └─> [loop] Rate Limit ──> Fetch Listing ──> Extract Details
                           └─> Score ──> Filter ──> Prep Sheets ──> Save ──> Send Success
```

### Key Configuration
- **ss.ge URL**: `https://home.ss.ge/en/real-estate/l/Flat/For-Rent?cityIdList=95&subdistrictIds=${subdistrictId}&page=1`
- **AI System Prompt**: Real Estate Copywriter — generates 3-language listings + Instagram/Facebook captions with hashtags
- **Google Sheets**: Two tabs — main usage tracking + Scraped_Examples
- **Telegram**: Bot sends chat_id-based replies

### Problems Identified
1. **Fragile scraping** — HTML parsing breaks when ss.ge changes layout; no retry logic
2. **No deduplication** — same listing can be scraped and saved multiple times
3. **Basic rate limiting** — fixed wait, no exponential backoff or adaptive delay
4. **Rigid routing** — hard-coded IF branches; adding new commands means rewiring nodes
5. **No error recovery** — if one listing fetch fails, unclear what happens to the batch
6. **Limited AI agent** — no tools, just text-in/text-out; can't autonomously decide to scrape
7. **No monitoring** — no alerts when scraping fails repeatedly, no health checks
8. **28 nodes** — hard to maintain, debug, and extend in n8n visual editor

---

## Improved Agentic Workflow Design

### Architecture: 3-Layer (per Agent.md)

```
Layer 1 (Directive)     → This file
Layer 2 (Orchestration) → AI Agent (you) reads this, calls scripts
Layer 3 (Execution)     → Python scripts in execution/
```

### New Design Principles

1. **Tool-based AI Agent** — instead of IF-branching, the AI Agent has tools it can call:
   - `scrape_neighborhood` — scrape ss.ge for a given neighborhood
   - `extract_keywords` — analyze scraped listings for high-performing SEO keywords
   - `generate_listing` — create multilingual property descriptions (boosted with keywords)
   - `save_to_sheets` — save data to Google Sheets
   - `send_telegram` — send messages to the user

2. **Deterministic scripts** — all HTTP requests, parsing, scoring, and sheet operations are in Python, not n8n Code nodes

3. **Retry & backoff** — exponential backoff on HTTP failures, with configurable max retries

4. **Deduplication** — check Google Sheets before saving; skip already-scraped listings (by URL)

5. **Batch processing** — scrape in batches of 5 with async, not one-by-one with fixed waits

6. **Structured logging** — every action logged to `.tmp/bot.log` for debugging

7. **Extensible commands** — adding a new command means adding a new tool, not rewiring nodes

### Execution Scripts

| Script | Purpose | Inputs | Outputs |
|--------|---------|--------|---------|
| `execution/telegram_bot.py` | Long-running Telegram bot listener | `.env` (BOT_TOKEN) | Dispatches to other scripts |
| `execution/scrape_ssge.py` | Scrape ss.ge listings | neighborhood, listing_type, max_listings | JSON array of listing objects |
| `execution/score_listings.py` | Calculate quality scores | JSON array of listings | Scored + filtered listings |
| `execution/extract_keywords.py` | Extract SEO keywords from listings | JSON listings file | Categorized keywords JSON |
| `execution/generate_content.py` | OpenAI content generation | raw listing data, --keywords | Multilingual descriptions + captions |
| `execution/sheets_manager.py` | Google Sheets read/write | action, data, sheet_name | Success/failure + row count |
| `execution/send_telegram.py` | Send Telegram messages | chat_id, message, parse_mode | Message sent confirmation |

### Environment Variables (`.env`)
```
TELEGRAM_BOT_TOKEN=your_bot_token
OPENAI_API_KEY=sk-...
GOOGLE_SHEETS_ID=your_spreadsheet_id
GOOGLE_CREDENTIALS_PATH=credentials.json
```

### New Workflow (n8n)

The improved n8n workflow is radically simpler — **8 nodes** instead of 28:

```
Telegram Trigger
  └─> AI Agent (with tools)
       ├─ Tool: Scrape ss.ge       → calls execution/scrape_ssge.py + score_listings.py
       ├─ Tool: Extract Keywords   → calls execution/extract_keywords.py
       ├─ Tool: Generate Content   → calls execution/generate_content.py (with --keywords)
       ├─ Tool: Save to Sheets     → calls execution/sheets_manager.py
       └─> Reply to User (Telegram)
```

The AI Agent decides what to do based on the user's message:
- "Scrape Vake for rentals" → calls scrape → score → extract keywords → save → reply with summary
- "Write a listing for this property: ..." → loads keywords → calls generate_content → save → reply
- "Hello" → just replies with a welcome message
- "Show me saved listings" → calls sheets_manager (read) → reply

### Keyword Extraction Pipeline

After scraping, the system automatically extracts high-performing keywords:

```
Scraped Listings → extract_keywords.py → .tmp/keywords_{neighborhood}.json
                                              ↓
                                    generate_content.py --keywords ...
                                              ↓
                                    SEO-optimized listing descriptions
```

Keywords are categorized into:
- **SEO** — search-optimized terms for ss.ge and Google ranking
- **Amenities** — property features (renovated, balcony, parking)
- **Location** — neighborhood-specific terms and landmarks
- **Emotional** — marketing triggers (cozy, spacious, bright)
- **Price/Value** — value positioning terms (affordable, premium)

Keywords **accumulate over time** — each new scrape enriches the keyword database,
making content generation progressively better and more data-driven.

### ss.ge Neighborhood Mapping
```python
NEIGHBORHOODS = {
    "vake": 41,
    "saburtalo": 42,
    "vera": 58,
    "mtatsminda": 57,
    "old_tbilisi": 43,
    "didube": 44,
    "chugureti": 45,
    "gldani": 46,
    "nadzaladevi": 47,
    "isani": 48,
    "samgori": 49,
    "dighomi": 50,
    "bagebi": 51,
    "sololaki": 52,
    # Add more as discovered
}
```

### Quality Scoring Algorithm
Score 0-100 based on:
- Description length (>100 chars = +20, >300 = +40)
- Has photos (yes = +20)
- Has price listed (yes = +15)
- Has area/rooms specified (yes = +15 each)
- Filter threshold: score >= 40

### Error Handling
- HTTP 429 (rate limit): exponential backoff starting at 2s, max 30s
- HTTP 5xx: retry 3 times then skip listing, log error
- ss.ge layout change: log parsing failure, alert user via Telegram
- Google Sheets API error: retry 3 times, then save to `.tmp/fallback.json`
- OpenAI API error: retry 2 times (paid tokens — check budget first)

### Learnings & Edge Cases
- ss.ge sometimes returns captcha pages — detect and wait 60s
- Listing pages can be deleted between search and individual fetch — skip gracefully
- Some neighborhoods have very few listings — report "only X found" instead of erroring
- Rate limit: minimum 1.5s between ss.ge requests to avoid IP block
- Google Sheets has a 10MB limit per sheet — monitor row count

---

## How to Run

1. Fill in `.env` with all required API keys
2. Place `credentials.json` (Google OAuth) in project root
3. Run: `python execution/telegram_bot.py`
4. Or use individual scripts standalone for testing

## How to Test

- `python execution/scrape_ssge.py --neighborhood vake --max 3` — test scraping
- `python execution/score_listings.py --input .tmp/test_listings.json` — test scoring
- `python execution/extract_keywords.py --input .tmp/scored_vake_rent_ka.json` — test keyword extraction
- `python execution/generate_content.py --input "2BR apartment in Vake, 800 USD" --keywords .tmp/keywords_vake.json` — test AI with keywords
- `python execution/sheets_manager.py --action read --sheet Scraped_Examples` — test sheets
