# Architecture

```
Website (widget.js or own UI)          WhatsApp bot / app (server to server)
            \                                   /
             POST /v1/{tenant}/chat  (X-Bot-Key)
                          |
                   app/main.py  (auth, origin check, rate limit)
                          |
                   app/bot.py  SupportBot.chat()
   1. input checks ............ guardrails.sensitive_input, length
   2. escalation rules ........ guardrails.detect_escalation
   3. retrieve knowledge ...... rag/index.py  (BM25, multi-section)
   4. Claude + tools .......... prompts.py (system prompt, tools)
        search_knowledge -> rag index
        search_products / product_detail / track_order /
        check_delivery_area / delivery_slots -> store_api.py -> client website API (live)
        handoff_to_human
   5. output checks ........... price evidence check, Urdu check
   6. save + log .............. storage.py (SQLite, PII masked)
```

| File | Role |
|---|---|
| `app/config.py` | Settings from env; tenant config model and loader |
| `app/rag/crawler.py` | Fetch pages / JSON, extract text, split by heading, FAQ JSON-LD, section routing |
| `app/rag/manual.py` | Load manual knowledge files with front matter |
| `app/rag/index.py` | BM25 index, Roman Urdu expansion, section boost and diversity, save/load |
| `app/rag/build.py` | Crawl + manual merge, keeps last good index on failure |
| `app/store_api.py` | Live lookups and the price formula (price × (1 − discount%)) |
| `app/prompts.py` | System prompt, tool schemas, fixed Urdu / Roman Urdu messages |
| `app/guardrails.py` | Escalation rules, sensitive input, PII masking, price check, language check |
| `app/bot.py` | The conversation engine (tool loop, checks, handoff, logging) |
| `app/storage.py` | SQLite conversations and events |
| `app/main.py` | FastAPI routes |
| `app/widget/widget.js` | Optional embeddable chat button |
| `scripts/ingest.py` | CLI: build index, test search |
| `tests/` | Offline tests with a fake Claude client and fake store API |

## Claude call

`client.beta.messages.create` with `model` (default `claude-opus-5-5`), `output_config.effort` (default
`low`), top-level `cache_control` (system prompt and tools are cached), and server-side refusal fallback
(`betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`). Tools use `strict: true`.

## Extending

- New language style: add an entry to `LANG_RULE` and `MESSAGES` in `app/prompts.py`.
- New live tool: add a method to `StoreApi`, a schema in `prompts.tools()`, a branch in
  `SupportBot._run_tool`, and a test.
- Embedding search: implement the same `search(query, k, section)` interface as `Index` and swap it in
  `app/main.py:get_bot`.
