# Real Estate Bot — User Guide

## What is this?

A smart Telegram bot that helps you work with apartment listings from **ss.ge** (Georgia's largest property platform). It can:

- **Search apartments** in any Tbilisi neighborhood
- **Analyze market prices** — tells you if a listing is fairly priced, cheap, or overpriced
- **Generate professional descriptions** in Georgian, English, and Russian
- **Save everything** to your Google Sheet automatically

---

## How to Use

### Step 1: Open the Bot

Click: https://t.me/Aiert4_bot

Or open Telegram and search for **@Aiert4_bot**.

### Step 2: Send a Message

Just type naturally in Georgian, English, or Russian. Here are some examples:

| What you want | What to type |
|---|---|
| Search apartments in Vake | `scrape vake` |
| Search apartments in Saburtalo | `scrape saburtalo` |
| Search rentals in Didube | `scrape didube` |
| Check if a price is fair | `Is $800/month for a 65sqm apartment in Vake fair?` |
| Get average price for an area | `What is the average price in Saburtalo?` |
| Compare neighborhoods | `Compare prices between Vake and Didube` |
| Generate a listing description | `Generate content for a 2-bedroom apartment in Vake with balcony` |
| Read data from your Sheet | `Show me what's in the sheet` |

### Step 3: View Results

- **Scrape results** — every listing with price, area, rooms, floor, quality score, and a direct link
- **Price analysis** — market range, deviation from average, and an AI explanation of whether the price is fair
- **Generated content** — professional descriptions in all 3 languages (KA / EN / RU)
- **Google Sheet** — everything is saved automatically

---

## Your Google Sheet

Link: https://docs.google.com/spreadsheets/d/14lrgO2Fvpi4TOWfZKg-jf-953RimRv11JsHMQCB3EtA/edit?usp=sharing

Your Google Sheet has three tabs:

| Tab Name | What's in it |
|---|---|
| **Scraped_Listings** | All apartments the bot has found — price, area, rooms, address, URL, quality score |
| **Generated_Listings** | All descriptions the bot has generated — titles and content in KA, EN, RU |
| **Market_Analysis** | Price analysis results — verdict, market range, deviation %, AI explanation |

The sheet updates automatically every time you use the bot.

---

## Tips

- **Be specific** — "scrape vake 3 rooms" works better than just "search"
- **One neighborhood at a time** — the bot handles one search per message
- **Wait for results** — scraping takes 10-30 seconds depending on how many listings exist
- **Generate after scraping** — the bot uses keywords from scraped listings to write better descriptions
- **Price questions are instant** — asking "is this price fair?" uses built-in market data, no scraping needed

---

## Need Help?

Contact:

- Telegram: @sandro1809
- Email: sandro@aiert.xyz
