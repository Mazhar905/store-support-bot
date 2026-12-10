# Add the bot to a new website

This guide takes a new client website from zero to a working chat. The bot runs as its own service; the
website never imports its code. It only calls the HTTP API (or loads `widget.js`).

## 1. Create the tenant

A tenant is one client website. Copy the example and rename it:

```bash
cp -r tenants/umerstore tenants/acmegrocer
rm tenants/acmegrocer/knowledge/*.md      # keep the folder, remove Umer Store's notes
```

The folder name (`acmegrocer`) is the tenant id used in every URL: `/v1/acmegrocer/chat`.
Use lowercase letters and digits only.

## 2. Edit `tenants/acmegrocer/config.yaml`

Set at least `name`, `base_url`, `contact`, `allowed_origins`, `pages`, `json_sources` and `live`.
Every field is explained in [TENANT_CONFIG.md](TENANT_CONFIG.md).

Pick the pages that answer customer questions: FAQ, delivery/shipping, returns/refunds, payment,
contact, about, terms, privacy, order tracking. Give each one a `section` (see
[KNOWLEDGE.md](KNOWLEDGE.md#sections)). Server-rendered HTML works best; pages that only render in the
browser with JavaScript come back empty (check the crawl report in step 4).

## 3. Set secrets

Generate a public key for the website and set it on the bot server (never commit it):

```bash
python -c "import secrets; print(secrets.token_urlsafe(24))"
# on the server, in .env:
BOT_KEY_ACMEGROCER=<that value>
```

This key is visible in the website's HTML, so it is not a password; it stops casual misuse. The real
protection is `allowed_origins` plus the per-IP rate limit.

## 4. Build the knowledge index

```bash
python -m scripts.ingest acmegrocer
```

The report lists every source with its chunk count. A source with `"chunks": 0` was not reachable, not
HTML/JSON, or rendered by JavaScript only. Test retrieval:

```bash
python -m scripts.ingest acmegrocer --search "delivery charges"
python -m scripts.ingest acmegrocer --search "return damaged item"
```

Then add hand-written notes for anything missing ([KNOWLEDGE.md](KNOWLEDGE.md)) and reload with
`python -m scripts.ingest acmegrocer --manual`.

## 5. Connect live lookups

Live tools answer prices, stock, order status and delivery areas at the moment of the question.
`app/store_api.py` reads the Umer Store (Next.js) API shapes:

| Tool | Config key | Request | Fields used from the response |
|---|---|---|---|
| search_products | `live.product_search` | `GET ...{q}` | `products[].id, name, avgPrice, discountPercent, inStock, maxOrderQty`, `pagination.total` |
| product_detail | `live.product_detail` | `GET ...{id}` | `brand, styleName, discountPercent, inStock, maxOrderQty, variants[].option1-3, price, qty, isActive` |
| track_order | `live.order_track` | `POST {orderNumber, emailOrPhone}` | `order.orderNumber, statusLabel, statusDescription, total, shippingRate, paymentMethod, createdAt, items[].name, quantity` |
| check_delivery_area | `live.delivery_check` | `GET ...{q}` | `deliverable, matched, message, suggestions` |
| delivery_slots | `live.delivery_slots` | `GET` | `slots[].dateLabel, label, window, available, reason` |

If the new website uses the same platform, only the paths change. For another platform (Shopify,
WooCommerce, a custom backend) write an adapter: subclass `StoreApi`, override the methods, and return
the same dictionaries. Keep the rule that `price` strings come straight from the store, already formatted
with the currency label. Leave a `live` key out and the bot simply says it cannot check that.

Order tracking must require the order number **and** the phone/email used at checkout, and must not
return the address. Keep that in any adapter.

## 6. Add the chat to the website

### Option A: the ready-made widget (any website)

Paste before `</body>`:

```html
<script src="https://BOT_HOST/widget.js"
        data-api="https://BOT_HOST" data-tenant="acmegrocer"
        data-key="PUBLIC_KEY" data-title="Help" data-color="#16a34a" defer></script>
```

It adds a floating button, keeps the conversation id in `localStorage`, shows Urdu replies right to left,
and shows a WhatsApp button when the bot hands off.

### Option B: your own chat UI

Call the API from the browser (or from your backend):

```js
async function askBot(message) {
  const res = await fetch("https://BOT_HOST/v1/acmegrocer/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Bot-Key": "PUBLIC_KEY" },
    body: JSON.stringify({
      message,
      conversation_id: localStorage.getItem("bot_conv"),
      page_url: location.pathname,
    }),
  });
  if (res.status === 429) return { reply: "Please wait a minute and try again." };
  const data = await res.json();
  localStorage.setItem("bot_conv", data.conversation_id);
  return data; // data.reply (Urdu), data.needs_human, data.handoff?.whatsapp_url, data.products
}
```

Render `reply` with `dir="rtl"` when it contains Urdu, show `handoff.whatsapp_url` as a button when
`needs_human` is true, and optionally show `products` as cards (name, price, link). Treat `reply` as plain
text (use `textContent`, not `innerHTML`).

### Option C: server to server (WhatsApp bot, mobile app)

```bash
curl -s https://BOT_HOST/v1/acmegrocer/chat \
  -H 'Content-Type: application/json' -H 'X-Bot-Key: PUBLIC_KEY' \
  -d '{"message":"Do you deliver to DHA?","conversation_id":"wa-923001234567"}'
```

Server calls send no `Origin`, so only the key is checked. Use a stable `conversation_id` per customer
(for example `wa-<phone>`) to keep context.

## 7. Before going live: checklist

- [ ] `GET /v1/acmegrocer/admin/index` shows chunks in delivery, payment, returns, contact, ordering
- [ ] Ask 10 real customer questions (English and Roman Urdu); answers are correct and in Urdu
- [ ] A product price question shows the same price as the website
- [ ] "my order came damaged" and "talk to a person" return `needs_human: true` with a WhatsApp link
- [ ] An order lookup without the phone/email is refused
- [ ] A card number or OTP in a message gets the warning reply
- [ ] Widget loads only from the allowed origin
- [ ] `BOT_ADMIN_KEY` is long and secret; admin endpoints are not linked from the site
- [ ] Reindex is scheduled (daily cron) and the owner knows where the unanswered list is
