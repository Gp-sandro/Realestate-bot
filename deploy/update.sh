#!/bin/bash
# =============================================================================
# Quick Update Script — Pull latest code and restart the bot
# =============================================================================
# Usage (from your local machine):
#   ssh root@YOUR_SERVER_IP "bash /opt/realestate-bot/deploy/update.sh"
#
# Or run directly on the server:
#   bash /opt/realestate-bot/deploy/update.sh
# =============================================================================

set -e

APP_DIR="/opt/realestate-bot"
cd "$APP_DIR"

echo "=== Pulling latest code ==="
git pull origin master

echo "=== Rebuilding and restarting ==="
docker compose up -d --build

echo "=== Done! Checking container status ==="
docker compose ps

echo ""
echo "Tail logs with: docker compose logs -f bot"
