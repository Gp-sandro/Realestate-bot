# Deployment Checklist

Step-by-step guide to go from local development to a running production bot.

---

## Pre-Deployment (Your Machine)

- [ ] **Push code to a private Git repo**
  ```
  # Create a private repo on GitHub, then:
  git remote add origin https://github.com/YOUR_USERNAME/realestate-bot.git
  git push -u origin master
  ```

- [ ] **Publish Google OAuth app to Production**
  1. Go to https://console.cloud.google.com/
  2. Select your project (aiert-486710)
  3. Navigate: APIs & Services > OAuth consent screen
  4. Click "Publish App" to move from Testing to Production
  5. This prevents the refresh token from expiring every 7 days

- [ ] **Set up client's OpenAI API key** (optional — separate billing)
  1. Go to https://platform.openai.com/
  2. Create a new project or API key with spending limits
  3. Update `OPENAI_API_KEY` in `.env`

- [ ] **Create a fresh Google Sheet for the client**
  1. Create a new Google Sheet
  2. Copy the Sheet ID from the URL (between `/d/` and `/edit`)
  3. Update `GOOGLE_SHEETS_ID` in `.env`
  4. Share the sheet with the client's email (Viewer or Editor)

---

## VPS Setup (One-Time)

- [ ] **Create a VPS** at https://www.hetzner.com/cloud
  - Plan: CX22 (~$4.50/mo) — 2 vCPU, 4GB RAM, 40GB disk
  - OS: Ubuntu 24.04
  - Location: Choose nearest to Tbilisi (Helsinki or Nuremberg)
  - Add your SSH key during setup

- [ ] **Run the server setup script**
  ```bash
  # From your local machine:
  scp deploy/setup-server.sh root@YOUR_SERVER_IP:/root/
  ssh root@YOUR_SERVER_IP "bash /root/setup-server.sh"
  ```

- [ ] **Clone repo and copy secrets to the server**
  ```bash
  ssh root@YOUR_SERVER_IP
  git clone https://github.com/YOUR_USERNAME/realestate-bot.git /opt/realestate-bot
  exit

  # Copy secrets from your local machine:
  scp .env root@YOUR_SERVER_IP:/opt/realestate-bot/
  scp credentials.json root@YOUR_SERVER_IP:/opt/realestate-bot/
  scp token.json root@YOUR_SERVER_IP:/opt/realestate-bot/
  ```

- [ ] **Start the bot**
  ```bash
  ssh root@YOUR_SERVER_IP
  cd /opt/realestate-bot
  mkdir -p .tmp
  docker compose up -d --build
  docker compose logs -f bot   # watch for "Bot is running..."
  ```

- [ ] **Test on Telegram** — send "scrape vake" and verify a response comes back

---

## Monitoring Setup

- [ ] **UptimeRobot** (free)
  1. Sign up at https://uptimerobot.com/
  2. Add a new monitor: Type = Ping, IP = YOUR_SERVER_IP
  3. Set alert contacts (your email)
  4. This emails you if the server goes down

- [ ] **Verify auto-restart works**
  ```bash
  # On the server, simulate a crash:
  docker compose restart bot
  docker compose ps   # Should show "Up" status after a few seconds
  ```

---

## Ongoing Maintenance

- **Update code**: `ssh root@SERVER "bash /opt/realestate-bot/deploy/update.sh"`
- **View logs**: `ssh root@SERVER "cd /opt/realestate-bot && docker compose logs --tail 100 bot"`
- **Restart**: `ssh root@SERVER "cd /opt/realestate-bot && docker compose restart bot"`
- **Check disk**: `ssh root@SERVER "df -h"` (40GB is plenty, but check monthly)

---

## Client Handoff

- [ ] Send the client:
  1. Telegram bot link: `t.me/YOUR_BOT_NAME`
  2. Google Sheet link (shared with their email)
  3. `deploy/CLIENT_GUIDE.md` (the usage guide)
- [ ] Walk them through it on a 15-minute call
- [ ] Agree on billing (suggested: $30-50/mo covers infra + maintenance)
