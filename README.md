# Tbilisi Real Estate Telegram Bot

Agentic Telegram bot that scrapes apartment listings from **ss.ge**, generates multilingual descriptions (Georgian / English / Russian), and stores everything in Google Sheets.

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
| `sheets_manager.py` | Reads/writes Google Sheets (scraped + generated tabs) |
| `send_telegram.py` | Sends messages via Telegram Bot API |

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
4. Run `python execution/sheets_manager.py read --sheet-name Sheet1` once locally to generate `token.json` via browser consent
5. **Publish** the OAuth consent screen to Production so the refresh token doesn't expire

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

See the deployment checklist in the plan document for full VPS setup instructions.

Quick deploy to any Linux VPS:

```bash
# On the server
git clone <your-private-repo-url> /opt/realestate-bot
cd /opt/realestate-bot
# Copy .env, credentials.json, token.json to this directory
docker compose up -d
```

## Maintenance

```bash
# View logs
docker compose logs -f bot

# Restart after code changes
git pull && docker compose up -d --build

# Clean old log files (run weekly via cron)
find .tmp -name "*.log" -mtime +7 -delete
```
