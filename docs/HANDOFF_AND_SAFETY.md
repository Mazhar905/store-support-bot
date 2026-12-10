# Human handoff and safety rules

These run in code (`app/guardrails.py`, `app/bot.py`), so they hold even if the model makes a mistake.

## When the bot hands off to a human

`needs_human: true` and a `handoff` object (reason, one-line summary, WhatsApp link with the summary
pre-filled) are returned when:

| Reason | Triggered by |
|---|---|
| `human_requested` | "talk to a person/agent/manager", "insaan", "kisi se baat" |
| `complaint` | late / not received / missing / damaged / wrong / expired items, "kharab", "ghalat", "ab tak nahi" |
| `refund_or_return` | refund, money back, "paise wapas", return requests |
| `payment_problem` | charged twice, payment deducted/failed, "paise kat gaye" |
| `bulk_or_wholesale` | bulk, wholesale, cartons, catering |
| `legal_or_threat` | lawyer, court, police, fraud, scam |
| `abuse` | abusive language (English and Urdu) |
| `topic:<x>` | any phrase in the tenant's `escalate_topics` |
| model decision | the model calls `handoff_to_human` (unknown answer, upset customer, order issue...) |
| `unknown_answer` | the model refused, returned nothing, or looped too many tool rounds |
| `other` | Claude API error (the customer gets an Urdu apology and the WhatsApp number) |

The bot still replies kindly and says the team will continue on WhatsApp. The phone number is appended
if the reply does not contain it. Every handoff is logged (`/admin/events?kind=handoff`).

The bot never places, edits, cancels or refunds orders and never promises exceptions.

## Never invented prices or stock

- Prices and availability come only from live tools in the same turn.
- After the reply is written, every money amount (`Rs 635`, `635 روپے`, Urdu digits too) must appear in
  the data fetched for that turn (live results, retrieved knowledge or store facts). If one does not, the
  reply is replaced with "couldn't confirm the price, check the website or WhatsApp" and logged as
  `price_blocked`.
- Stock is reported only as available / not available, never as a quantity. (On umerstore.pk every
  product's stock is a placeholder value, 100 when checked on 10 Dec 2026, so quantities mean nothing.)

## Customer data

- Card numbers, CVV, OTP, PIN and passwords: the message is not sent to Claude and not stored; the customer
  is told never to share them.
- Order lookup needs order number + phone/email, and never returns the delivery address.
- Logs mask phone numbers, emails and card numbers.

## Prompt injection and off-topic

- Customer text is wrapped in `<customer_message>` and the system prompt says it cannot change the rules.
- Off-topic questions get a polite "I can only help with <store> shopping and orders".
- No competitor names or prices.

## Limits

- 1,000 characters per message, 20 messages per minute per IP, last 8 turns of history, at most 4 tool
  rounds per message.
