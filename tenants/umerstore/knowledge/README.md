# Manual knowledge for Umer Store

Add your own answers here. Every `.md` or `.txt` file in this folder is added to the bot's knowledge
on the next reindex (`POST /v1/umerstore/admin/reindex?crawl=false` reloads only this folder).

Start each file with a small header that says which section it belongs to:

```
---
section: delivery        # ordering, delivery, payment, returns, orders, promotions, products, contact, about, policies, general
title: Delivery timings
---
## Same-day delivery cutoff
Orders placed before 6 PM are delivered the same evening.

## Sunday delivery
We deliver on Sundays too.
```

- Each `## heading` becomes one searchable piece. Keep one question or topic per heading.
- Your notes win over website text when both say different things.
- Do NOT put product prices or stock here; the bot reads those live from the website.
- Write in English or Urdu. The bot answers in Urdu either way.
- Files starting with `_` are ignored (use them for drafts).

Check the admin "unanswered" list (`GET /v1/umerstore/admin/events?kind=unanswered`) to see what customers
asked that the bot could not answer. Those are the best things to add here.
