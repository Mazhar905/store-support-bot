# Tenant config reference (`tenants/<id>/config.yaml`)

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | Store name used in replies and the system prompt |
| `name_urdu` | no | Urdu spelling of the name |
| `base_url` | yes | Website root, e.g. `https://www.umerstore.pk`. All `path`s are relative to it |
| `reply_language` | no | `ur` (Urdu script, default) or `roman_ur` (Roman Urdu) |
| `currency_label` | no | Prefix for prices, default `Rs` |
| `public_keys` | no | Keys accepted in `X-Bot-Key`. Prefer env `BOT_KEY_<ID>` so keys stay out of git. Empty and no env key = no key check |
| `allowed_origins` | yes for browsers | Exact origins allowed to call the chat from a browser |
| `contact.whatsapp` | recommended | Digits with country code (`923080947650`); builds `wa.me` handoff links |
| `contact.phone_display` | recommended | Number as shown to customers; added to every handoff reply |
| `contact.email`, `contact.address`, `contact.hours` | no | Facts the bot can always state |
| `policy_notes` | no | Short always-true rules added to the system prompt (keep under 10 lines; put details in knowledge files) |
| `escalate_topics` | no | Extra words/phrases that always trigger a human handoff |
| `pages[]` | yes | HTML pages to crawl: `{path, section, title}` |
| `json_sources[]` | no | Public JSON endpoints to flatten into text: `{path, section, title, keep_keys, drop_keys}` |
| `live.*` | no | Live lookup endpoints, see [INTEGRATION.md](INTEGRATION.md#5-connect-live-lookups) |

## `json_sources` tips

- `keep_keys`: keep only these top-level keys.
- `drop_keys`: remove keys anywhere in the JSON. Drop ids, timestamps, emails, internal flags and anything
  confusing for customers (Umer Store drops `tax_rate` and the payment-gateway flags because they would
  make the bot say wrong things).
- Never point a JSON source at an endpoint that returns customer data or secrets. Everything indexed can be
  quoted to any customer.

## Environment variables (server)

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Claude API key (or sign in on the server with `ant auth login`) |
| `BOT_MODEL` | `claude-opus-5-5` | Claude model. `claude-sonnet-5-5` / `claude-haiku-5-5` cost less |
| `BOT_EFFORT` | `low` | Claude effort level (`low`, `medium`, `high`) |
| `BOT_DATA_DIR` | `./data` | Indexes and the SQLite log |
| `BOT_TENANTS_DIR` | `./tenants` | Tenant folders |
| `BOT_ADMIN_KEY` | none | Required for `/admin` endpoints |
| `BOT_KEY_<TENANT>` | none | Public widget key for that tenant (upper-case tenant id) |
