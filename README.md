# Store Support Bot

A customer support chatbot for online stores. Customers ask in English (or Roman Urdu / Urdu); the bot
answers in Urdu. It is a separate service: a website talks to it only through the HTTP API below (or the
optional `widget.js`), so the same bot can serve several client websites ("tenants").

First tenant: **Umer Store** (`tenants/umerstore`, https://www.umerstore.pk).

## Documentation

| Guide | For |
|---|---|
| [docs/INTEGRATION.md](docs/INTEGRATION.md) | **Start here:** add the bot to a new website, step by step (config, keys, knowledge, live lookups, widget or own UI, go-live checklist) |
| [docs/TENANT_CONFIG.md](docs/TENANT_CONFIG.md) | Every `config.yaml` field and environment variable |
| [docs/KNOWLEDGE.md](docs/KNOWLEDGE.md) | Automatic and manual RAG, sections, writing knowledge files, finding gaps |
| [docs/HANDOFF_AND_SAFETY.md](docs/HANDOFF_AND_SAFETY.md) | When it hands off to a human, price/stock rules, customer data |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Local run, Docker, nginx, cron reindex, backups |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Code map, request flow, how to extend |

## How it answers

1. **Input checks**: messages over 1,000 characters are refused; card numbers, CVV, OTP, PIN or passwords
   are never sent to the model or stored, and the customer is warned not to share them.
2. **Escalation rules** (in code, not left to the model): complaints (late, missing, damaged, wrong,
   expired), refunds/returns, payment problems, "talk to a person", bulk/wholesale, legal threats and abuse
   are always flagged for a human, with a WhatsApp link.
3. **Knowledge retrieval (RAG)** from several sections at once: ordering, delivery, payment, returns,
   orders, promotions, products, contact, about, policies. Roman Urdu words are mapped to English search
   terms (`kharab`, `wapas`, `qeemat`, `kitne`, `delivery charges`...).
4. **Claude with live tools**: `search_products`, `product_detail` (prices, variants, in stock or not),
   `track_order` (needs order number **and** the phone/email used at checkout), `check_delivery_area`,
   `delivery_slots`, `search_knowledge`, `handoff_to_human`.
5. **Output checks**: every money amount in the reply must appear in data fetched in that turn, otherwise
   the reply is replaced with "I couldn't confirm the price, see the website or WhatsApp". Replies not in
   Urdu are rewritten once. Stock quantities are never stated, only available / not available.
6. **Logging**: conversations, handoffs, unanswered questions, blocked prices and feedback go to SQLite
   (phone, email and card numbers masked), so the owner sees what knowledge to add.

## Knowledge: automatic + manual

- **Automatic**: `tenants/<id>/config.yaml` lists website pages (`pages:`) and public JSON endpoints
  (`json_sources:`), each tagged with a section. Reindex crawls them. FAQ JSON-LD is split into one chunk
  per question and routed to the right section. Nav, header, footer and forms are dropped. A failed crawl
  never wipes a working index.
- **Manual**: drop `.md`/`.txt` files in `tenants/<id>/knowledge/` (see the README there). Front matter
  sets the section; each `## heading` becomes a chunk. Manual notes outrank website text.
  `_todo-store-owner.md` lists the gaps found on umerstore.pk (hours, same-day cutoff, bulk orders...).
- **Live data is never indexed**: prices, stock, order status and delivery slots are fetched at answer time.

## Run

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # set ANTHROPIC_API_KEY (or run `ant auth login`), BOT_ADMIN_KEY, BOT_KEY_UMERSTORE
set -a; . ./.env; set +a
python -m scripts.ingest umerstore                     # crawl the site + manual docs
python -m scripts.ingest umerstore --search "delivery charges"
uvicorn app.main:app --host 127.0.0.1 --port 8088
pytest -q                                              # 24 tests, no network or API key needed
```

The server that runs this must be able to reach the store website (for crawling and live lookups) and
`api.anthropic.com`.

## API contract (v1)

Auth: public calls send `X-Bot-Key: <tenant public key>` (from `public_keys` in config or env
`BOT_KEY_<TENANT>`); browser calls must come from an `allowed_origins` origin. Admin calls send
`X-Admin-Key: <BOT_ADMIN_KEY>`. Rate limit: 20 chat messages per minute per IP (HTTP 429).

### `POST /v1/{tenant}/chat`

Request:
```json
{ "message": "What are the delivery charges?", "conversation_id": null, "page_url": "/products/abc" }
```
- `message`: 1 to 1,000 useful characters (up to 4,000 accepted, longer gets a "please shorten" reply).
- `conversation_id`: send back the id from the previous reply to keep context (last 8 turns). Omit to start.
- `page_url`: optional, the page the customer is on.

Response 200:
```json
{
  "conversation_id": "9f1c...",
  "reply": "ڈیلیوری فیس Rs 300 ہے، اور Rs 6,000 یا اس سے زیادہ کے آرڈر پر ڈیلیوری مفت ہے۔",
  "language": "ur",
  "needs_human": false,
  "handoff": null,
  "sources": [{"title": "Where do you deliver, and how fast?", "section": "delivery",
               "url": "https://www.umerstore.pk/faqs", "origin": "auto"}],
  "products": [],
  "flags": []
}
```
- `handoff` when `needs_human` is true:
  `{"reason": "complaint", "summary": "eggs arrived broken", "whatsapp_url": "https://wa.me/923080947650?text=..."}`.
  Reasons: `human_requested, complaint, refund_or_return, payment_problem, order_issue, bulk_or_wholesale,
  unknown_answer, upset_customer, legal_or_threat, abuse, other`.
- `products`: live results when the bot searched products:
  `{"id", "name", "price": "Rs 635", "in_stock": true, "max_per_order": 10, "url", "regular_price"?, "discount_percent"?}`.
- `flags`: diagnostics such as `price_blocked`, `language_retry`, `sensitive_input`, `api_error`, `refusal`.
- Errors: 401 bad key, 403 origin not allowed, 404 unknown tenant, 422 invalid body, 429 rate limit.
  If Claude is down the endpoint still returns 200 with an Urdu apology, the WhatsApp number and
  `needs_human: true`.

### `POST /v1/{tenant}/feedback`
`{"conversation_id": "...", "helpful": false, "comment": "wrong price"}` → `{"ok": true}`

### `GET /widget.js`
```html
<script src="https://BOT_HOST/widget.js" data-api="https://BOT_HOST" data-tenant="umerstore"
        data-key="PUBLIC_KEY" data-title="Umer Store Help" defer></script>
```

### Admin
| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/{tenant}/admin/reindex?crawl=true` | Crawl the website and reload manual docs (`crawl=false`: manual docs only) |
| GET | `/v1/{tenant}/admin/index` | Chunk counts per section, last build time, per-source crawl report |
| GET | `/v1/{tenant}/admin/search?q=...&section=...` | Test retrieval without calling Claude |
| GET | `/v1/{tenant}/admin/events?kind=unanswered` | `handoff`, `unanswered`, `no_knowledge`, `price_blocked`, `sensitive_input`, `feedback` |
| GET | `/v1/{tenant}/admin/conversations/{id}` | Full (masked) conversation |
| GET | `/health` | Liveness |

## Adding another client website

1. Copy `tenants/umerstore` to `tenants/<new>`; edit `config.yaml` (base URL, contact, pages, JSON
   sources, live endpoints, language `ur` or `roman_ur`).
2. Set `BOT_KEY_<NEW>` and `allowed_origins`.
3. `python -m scripts.ingest <new>`.

The live endpoints (`live:`) expect the Umer Store response shapes (`/api/products`, `/api/orders/track`...).
A different platform (Shopify, WooCommerce) needs an adapter in `app/store_api.py`.

## Model

Claude Opus 5.5 (`claude-opus-5-5`) at `low` effort by default, with server-side refusal fallback enabled.
Change with `BOT_MODEL` / `BOT_EFFORT` (e.g. `claude-sonnet-5-5` or `claude-haiku-5-5` to lower cost).
The system prompt and tools are cached between requests.
