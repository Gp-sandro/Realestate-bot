#!/bin/bash
# =============================================================================
# VPS Setup Script — Run this ONCE on a fresh Ubuntu 22.04/24.04 server
# =============================================================================
# Usage:
#   1. SSH into your VPS:  ssh root@YOUR_SERVER_IP
#   2. Upload this script: scp deploy/setup-server.sh root@YOUR_SERVER_IP:/root/
#   3. Run it:             bash /root/setup-server.sh
# =============================================================================

set -e

echo "=== [1/5] Updating system ==="
apt-get update && apt-get upgrade -y

echo "=== [2/5] Installing Docker ==="
if ! command -v docker &> /dev/null; then
    curl -fsSL https://get.docker.com | sh
    systemctl enable docker
    systemctl start docker
    echo "Docker installed successfully."
else
    echo "Docker already installed, skipping."
fi

echo "=== [3/5] Installing Docker Compose plugin ==="
if ! docker compose version &> /dev/null; then
    apt-get install -y docker-compose-plugin
    echo "Docker Compose plugin installed."
else
    echo "Docker Compose already available, skipping."
fi

echo "=== [4/5] Creating application directory ==="
APP_DIR="/opt/realestate-bot"
mkdir -p "$APP_DIR/.tmp"
echo "App directory: $APP_DIR"

echo "=== [5/5] Setting up log rotation cron ==="
# Clean log files older than 7 days, every Sunday at 3 AM
CRON_JOB="0 3 * * 0 find $APP_DIR/.tmp -name '*.log' -mtime +7 -delete"
(crontab -l 2>/dev/null | grep -v "realestate-bot"; echo "$CRON_JOB") | crontab -
echo "Log rotation cron job added."

echo ""
echo "============================================="
echo " Server setup complete!"
echo "============================================="
echo ""
echo "Next steps:"
echo "  1. Clone your repo into $APP_DIR:"
echo "     git clone YOUR_REPO_URL $APP_DIR"
echo ""
echo "  2. Copy secrets to $APP_DIR:"
echo "     scp .env credentials.json token.json root@SERVER:$APP_DIR/"
echo ""
echo "  3. Start the bot:"
echo "     cd $APP_DIR && docker compose up -d --build"
echo ""
echo "  4. Check logs:"
echo "     docker compose logs -f bot"
echo ""
