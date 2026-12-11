#!/usr/bin/env bash
# One-time install of the Store Support Bot on an Ubuntu/Debian server (run with sudo).
# Usage: sudo bash deploy/install.sh
# Afterwards: edit /opt/store-support-bot/.env (API key, admin key, widget key), then
#   sudo systemctl restart store-support-bot
set -euo pipefail
APP_DIR=/opt/store-support-bot
APP_USER=supportbot
REPO=${REPO:-https://github.com/Mazhar905/store-support-bot.git}

python3 -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ needed"'
apt-get install -y python3-venv >/dev/null

id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
if [ ! -d "$APP_DIR/.git" ]; then
  git clone "$REPO" "$APP_DIR"
fi
cd "$APP_DIR"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
mkdir -p data
if [ ! -f .env ]; then
  cp .env.example .env
  sed -i "s|^BOT_DATA_DIR=.*|BOT_DATA_DIR=$APP_DIR/data|; s|^BOT_TENANTS_DIR=.*|BOT_TENANTS_DIR=$APP_DIR/tenants|" .env
  sed -i "s|^BOT_ADMIN_KEY=.*|BOT_ADMIN_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')|" .env
  sed -i "s|^BOT_KEY_UMERSTORE=.*|BOT_KEY_UMERSTORE=$(python3 -c 'import secrets;print(secrets.token_urlsafe(24))')|" .env
  echo ">>> Created $APP_DIR/.env. Add ANTHROPIC_API_KEY there."
fi
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 600 .env

install -m 644 deploy/store-support-bot.service /etc/systemd/system/store-support-bot.service
install -m 644 deploy/store-support-bot-reindex.service /etc/systemd/system/
install -m 644 deploy/store-support-bot-reindex.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now store-support-bot
systemctl enable --now store-support-bot-reindex.timer
sleep 2
curl -fsS http://127.0.0.1:8088/health && echo
echo ">>> Next: add deploy/nginx-location.conf to the umerstore.pk server block, nginx -t, reload nginx."
