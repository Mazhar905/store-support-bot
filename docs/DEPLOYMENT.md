# Running and deploying

## Requirements

- Python 3.10+ (or Docker)
- Network access to the client websites and to `api.anthropic.com`
- A Claude API key (or `ant auth login` on the server)

## Local

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && nano .env
set -a; . ./.env; set +a
python -m scripts.ingest umerstore
uvicorn app.main:app --host 127.0.0.1 --port 8088
pytest -q          # offline tests, no key needed
```

Quick test:

```bash
curl -s localhost:8088/v1/umerstore/chat -H 'Content-Type: application/json' \
  -H "X-Bot-Key: $BOT_KEY_UMERSTORE" -d '{"message":"What are the delivery charges?"}'
```

## Docker

```bash
docker build -t store-support-bot .
docker run -d --name support-bot --env-file .env -p 127.0.0.1:8088:8088 -v bot-data:/data store-support-bot
docker exec support-bot python -m scripts.ingest umerstore
```

## Production install (Ubuntu VPS, systemd)

```bash
git clone https://github.com/Mazhar905/store-support-bot.git /tmp/ssb && sudo bash /tmp/ssb/deploy/install.sh
sudo nano /opt/store-support-bot/.env          # set ANTHROPIC_API_KEY
sudo systemctl restart store-support-bot
sudo -u supportbot bash -c 'cd /opt/store-support-bot && set -a && . ./.env && .venv/bin/python -m scripts.ingest umerstore'
```

This creates a `supportbot` system user, installs to `/opt/store-support-bot`, generates the admin and widget
keys in `.env`, runs the API on `127.0.0.1:8088` (`store-support-bot.service`) and refreshes the knowledge
daily at 04:15 (`store-support-bot-reindex.timer`). Logs: `journalctl -u store-support-bot -f`.
Update: `cd /opt/store-support-bot && sudo -u supportbot git pull && sudo systemctl restart store-support-bot`.

## Behind nginx (same VPS as the website)

Use `deploy/nginx-location.conf` (it also blocks `/admin` from the internet). Short version:

```nginx
location /bot/ {
    proxy_pass http://127.0.0.1:8088/;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header Host $host;
}
```

The widget then uses `data-api="https://www.example.com/bot"`. A separate subdomain
(`bot.example.com`) also works and keeps the bot independent of any one client.

Run one uvicorn worker: rate limiting and the bot cache are in memory. For more traffic, move them to
Redis first.

## Keep knowledge fresh

The systemd timer above does this. Without systemd, use cron:

```cron
15 4 * * * cd /opt/store-support-bot && . .venv/bin/activate && set -a && . ./.env && python -m scripts.ingest umerstore >> data/ingest.log 2>&1
```

A running server keeps its loaded index until `POST /v1/<id>/admin/reindex` (which reloads it), or a
restart. The cron above rebuilds the file; call the reindex endpoint instead if you want the running
server to pick it up at once.

## Backups

`data/bot.sqlite3` holds conversations and the handoff/unanswered log. `data/<tenant>/index.json` can
always be rebuilt.
