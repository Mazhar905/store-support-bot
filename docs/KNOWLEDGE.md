# Knowledge (RAG): automatic and manual

The bot answers policy questions from a per-tenant index stored at `data/<tenant>/index.json`.
It has two kinds of content:

| | Automatic | Manual |
|---|---|---|
| Source | Pages and JSON feeds in `config.yaml` | `.md` / `.txt` files in `tenants/<id>/knowledge/` |
| Updated by | `python -m scripts.ingest <id>` or `POST /admin/reindex` | Editing files, then `--manual` or `reindex?crawl=false` |
| Weight | 1.0 | 1.5 by default (wins over website text) |
| Shown as | `origin: "auto"` | `origin: "manual"` |

Live data (prices, stock, orders, delivery slots) is never indexed; see INTEGRATION.md.

## Sections

Every chunk has one section. Retrieval returns the best chunk from each matching section first, so a
question that touches two topics ("delivery fee and can I pay cash?") gets both.

`ordering, delivery, payment, returns, orders, promotions, products, contact, about, policies, general`

FAQ pages are split per question, and each question is routed to its own section by keywords
(`app/rag/crawler.py`, `_FAQ_ROUTES`).

## Writing a manual document

```markdown
---
section: delivery
title: Delivery timings
priority: 1.5          # optional
---
## Same-day delivery cutoff
Orders placed before 6 PM are delivered the same evening. Later orders arrive the next morning.

## Sunday delivery
We deliver on Sundays too.
```

Rules:
- One topic per `## heading`. Each heading becomes one chunk. The heading is searched too, so phrase it
  the way customers ask.
- Write facts, not instructions to the bot.
- No prices or stock levels (they go stale; the bot reads them live). Fixed fees such as a delivery charge
  are fine if you update them when they change.
- No private data (supplier numbers, staff phones, bank account numbers you don't want shared).
- Files starting with `_` and `README.md` are ignored. Use `_draft.md` for work in progress.

## Finding what to add

- `GET /v1/<id>/admin/events?kind=unanswered`: questions the bot handed to a human because it did not know.
- `kind=no_knowledge`: questions where nothing matched in the index.
- `kind=price_blocked`: replies stopped by the price check (often a sign the product search missed).
- `kind=feedback`: thumbs-down comments from the widget or your UI.

## Search quality

Retrieval is BM25 keyword search with Roman Urdu / Urdu word expansion (`EXPAND` in `app/rag/index.py`).
If customers use a word the bot misses, add it to `EXPAND`, e.g. `"chawal": ["rice"]`. Test with
`GET /admin/search?q=...` or `python -m scripts.ingest <id> --search "..."`.
