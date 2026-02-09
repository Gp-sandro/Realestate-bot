# Real Estate Bot — User Guide

## What is this?

A smart Telegram bot that helps you work with apartment listings from **ss.ge** (Georgia's largest property platform). It can:

- **Search apartments** in any Tbilisi neighborhood
- **Generate professional descriptions** in Georgian, English, and Russian
- **Save everything** to your Google Sheet automatically

---

## How to Use

### Step 1: Open the Bot

Open Telegram and search for your bot, or click the link provided to you.

### Step 2: Send a Message

Just type naturally. Here are some examples of what you can say:

| What you want | What to type |
|---|---|
| Search apartments in Vake | `scrape vake` |
| Search apartments in Saburtalo | `scrape saburtalo` |
| Search rentals in Didube | `scrape didube` |
| Generate a listing description | `generate content for a 2-bedroom apartment in Vake with balcony` |
| Read data from your Sheet | `show me what's in the sheet` |

You can write in **Georgian**, **English**, or **Russian** — the bot understands all three.

### Step 3: View Results

- **Scrape results** appear directly in Telegram with details: price, area, rooms, address, and a link to the listing
- **Generated content** is shown in all 3 languages (KA / EN / RU) right in the chat
- **Everything is also saved** to your Google Sheet automatically

---

## Your Google Sheet

Your Google Sheet has two tabs:

| Tab Name | What's in it |
|---|---|
| **Scraped_Listings** | All apartments the bot has found — price, area, rooms, address, URL, quality score |
| **Generated_Listings** | All descriptions the bot has generated — titles and content in KA, EN, RU |

The sheet updates automatically every time you use the bot. You can view, filter, and share it like any normal Google Sheet.

---

## Tips

- **Be specific** — "scrape vake 3 rooms" works better than just "search"
- **One neighborhood at a time** — the bot handles one search per message
- **Wait for results** — scraping takes 10-30 seconds depending on how many listings exist
- **Generate after scraping** — the bot uses keywords from scraped listings to write better descriptions

---

## Need Help?

Contact: [YOUR CONTACT INFO HERE]

- Telegram: @your_username
- Email: your@email.com
