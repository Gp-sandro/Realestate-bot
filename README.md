# Tbilisi Real Estate Telegram Bot

Agentic Telegram bot that scrapes apartment listings from **ss.ge**, analyzes market prices, generates multilingual descriptions (Georgian / English / Russian), and stores everything in Google Sheets.

## Architecture

3-layer system:

- **Directive** — Markdown SOPs in `directives/`
- **Orchestration** — AI agent (`telegram_bot.py`) uses OpenAI function calling to decide which tools to run
- **Execution** — Deterministic Python scripts in `execution/`

## Execution Scripts

| Script | Purpose |
|---|---|
| `telegram_bot.py` | Main entry point — Telegram polling + AI agent |
| `scrape_ssge.py` | Scrapes listings from ss.ge (EN + KA) |
| `score_listings.py` | Scores listing quality (completeness, photos, price) |
| `extract_keywords.py` | Extracts SEO keywords + structural patterns via AI |
| `generate_content.py` | Generates multilingual property descriptions |
| `analyze_price.py` | Market price analysis — fair/below/above verdict with AI explanation |
| `sheets_manager.py` | Reads/writes Google Sheets (scraped, generated, analysis tabs) |
| `send_telegram.py` | Sends messages via Telegram Bot API |

## Features

- **Scrape** — Find apartments on ss.ge by neighborhood, type (rent/sale), language (KA/EN)
- **Score** — Auto-score listings by data quality (description, images, price, area)
- **Extract Keywords** — AI-powered SEO keyword extraction from scraped listings
- **Generate Content** — Multilingual property descriptions in Georgian, English, and Russian
- **Analyze Price** — Compare any listing price against Tbilisi market benchmarks (Galt & Taggart data) with condition/floor/size adjustments and AI-powered verdicts
- **Google Sheets** — Auto-save scraped listings, generated content, and price analyses to separate tabs
- **Multilingual** — Bot responds in the user's language (Georgian, English, or Russian)

## Setup

### 1. Prerequisites

- Python 3.10+
- Docker & Docker Compose (for production)

### 2. Environment Variables

Copy `.env.example` to `.env` and fill in:

```
OPENAI_API_KEY=sk-...
TELEGRAM_BOT_TOKEN=...          # from @BotFather
GOOGLE_SHEETS_ID=...            # from the Google Sheet URL
GOOGLE_CREDENTIALS_PATH=credentials.json
```

### 3. Google OAuth

1. Create a project in [Google Cloud Console](https://console.cloud.google.com/)
2. Enable the **Google Sheets API**
3. Create OAuth 2.0 credentials (Desktop app), download as `credentials.json`
4. Run `python execution/sheets_manager.py --action read --sheet Sheet1` once locally to generate `token.json` via browser consent
5. Set the OAuth consent screen to **Internal** or **Production** so the refresh token doesn't expire

### 4. Run Locally

```bash
python -m venv venv
source venv/bin/activate  # or venv\Scripts\activate on Windows
pip install -r requirements.txt
python execution/telegram_bot.py
```

### 5. Run with Docker (Production)

```bash
docker compose up -d --build
docker compose logs -f bot      # tail logs
```

## Deployment

Quick deploy to any Linux VPS:

```bash
# On the server
git clone <your-private-repo-url> /opt/realestate-bot
cd /opt/realestate-bot
# Copy .env, credentials.json, token.json to this directory
docker compose up -d
```

See `deploy/DEPLOYMENT_CHECKLIST.md` for full step-by-step instructions.

## Maintenance

```bash
# View logs
docker compose logs -f bot

# Restart after code changes
docker compose up -d --build

# Clean old log files (run weekly via cron)
find .tmp -name "*.log" -mtime +7 -delete
```

## Google Sheet Tabs

| Tab | Contents |
|---|---|
| `Scraped_Listings` | All scraped apartments — URL, price, area, rooms, floor, quality score |
| `Generated_Listings` | AI-generated descriptions — titles and content in KA, EN, RU |
| `Market_Analysis` | Price analysis results — verdict, deviation %, market ranges, AI analysis |
