"""The conversation engine.

One call to SupportBot.chat() = one customer message in, one Urdu reply out.
Steps: input checks -> escalation rules -> retrieve knowledge from several
sections -> Claude with live tools -> output checks (prices, language) ->
save + log.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

import anthropic

from app.config import Settings, Tenant
from app.guardrails import detect_escalation, is_mostly_urdu, sensitive_input, unsupported_amounts
from app.prompts import msg, system_prompt, tools
from app.rag.index import Hit, Index
from app.storage import Store
from app.store_api import StoreApi

log = logging.getLogger(__name__)

MAX_INPUT_CHARS = 1000
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass
class Handoff:
    reason: str
    summary: str
    whatsapp_url: str | None


@dataclass
class ChatResult:
    conversation_id: str
    reply: str
    language: str
    needs_human: bool = False
    handoff: Handoff | None = None
    sources: list[dict] = field(default_factory=list)
    products: list[dict] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


def _format_knowledge(hits: list[Hit]) -> str:
    if not hits:
        return "<knowledge>(no matching excerpts)</knowledge>"
    parts = []
    for h in hits:
        c = h.chunk
        parts.append(
            f'<excerpt section="{c.section}" origin="{c.origin}" title="{c.title}" source="{c.source}">\n{c.text}\n</excerpt>'
        )
    return "<knowledge>\n" + "\n".join(parts) + "\n</knowledge>"


def _text_of(content: list[Any]) -> str:
    return "\n".join(getattr(b, "text", "") for b in content if getattr(b, "type", "") == "text").strip()


class SupportBot:
    def __init__(self, tenant: Tenant, index: Index, store: Store, settings: Settings,
                 client: Any | None = None, api: StoreApi | None = None):
        self.t = tenant
        self.index = index
        self.store = store
        self.s = settings
        self.client = client or anthropic.Anthropic(max_retries=2, timeout=60.0)
        self.api = api or StoreApi(tenant)
        self._system = system_prompt(tenant)
        self._tools = tools()

    # ------------------------------------------------------------------ tools
    def _run_tool(self, name: str, args: dict, ctx: dict) -> dict:
        if name == "search_knowledge":
            section = args.get("section")
            hits = self.index.search(args.get("query", ""), k=5, section=None if section in (None, "any") else section)
            ctx["hits"] += hits
            return {"excerpts": [
                {"section": h.chunk.section, "origin": h.chunk.origin, "title": h.chunk.title, "text": h.chunk.text}
                for h in hits
            ] or "no matches"}
        if name == "search_products":
            res = self.api.search_products(args.get("query", ""))
            ctx["products"] += res.get("results", []) if isinstance(res, dict) else []
            return res
        if name == "product_detail":
            return self.api.product_detail(args.get("product_id", ""))
        if name == "track_order":
            return self.api.track_order(args.get("order_number", ""), args.get("phone_or_email", ""))
        if name == "check_delivery_area":
            return self.api.check_delivery_area(args.get("area", ""))
        if name == "delivery_slots":
            return self.api.delivery_slots()
        if name == "handoff_to_human":
            ctx["handoff"] = (args.get("reason", "other"), args.get("summary", ""))
            return {"ok": True, "whatsapp": self.t.contact.phone_display,
                    "instruction": "Tell the customer a team member will continue on WhatsApp and give the number."}
        return {"error": f"unknown tool {name}"}

    # ------------------------------------------------------------------ model
    def _create(self, messages: list[dict]) -> Any:
        return self.client.beta.messages.create(
            model=self.s.model,
            max_tokens=4000,
            system=self._system,
            tools=self._tools,
            messages=messages,
            output_config={"effort": self.s.effort},
            cache_control={"type": "ephemeral"},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )

    def _loop(self, messages: list[dict], ctx: dict) -> tuple[str, str]:
        """Run the tool loop. Returns (reply_text, stop_reason)."""
        resp = None
        for _ in range(self.s.max_tool_rounds + 1):
            resp = self._create(messages)
            if resp.stop_reason == "refusal":
                return "", "refusal"
            if resp.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": resp.content})
                continue
            uses = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
            if resp.stop_reason != "tool_use" or not uses:
                return _text_of(resp.content), resp.stop_reason
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for u in uses:
                try:
                    out = self._run_tool(u.name, dict(u.input or {}), ctx)
                    is_err = isinstance(out, dict) and "error" in out
                except Exception as e:  # a broken tool must not break the chat
                    log.exception("tool %s failed", u.name)
                    out, is_err = {"error": "lookup failed"}, True
                payload = json.dumps(out, ensure_ascii=False)
                ctx["evidence"].append(payload)
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": payload, "is_error": is_err})
            messages.append({"role": "user", "content": results})
        return (_text_of(resp.content) if resp else ""), "max_rounds"

    # ------------------------------------------------------------------ main
    def chat(self, message: str, conversation_id: str | None = None, page_url: str | None = None) -> ChatResult:
        conv = conversation_id or uuid.uuid4().hex
        lang = self.t.reply_language
        text = (message or "").strip()
        wa = self.t.whatsapp_link()

        if len(text) > MAX_INPUT_CHARS:
            return ChatResult(conv, msg(self.t, "too_long"), lang, flags=["too_long"])

        if sensitive_input(text):
            reply = msg(self.t, "sensitive")
            self.store.add_turn(conv, self.t.id, text, reply)
            self.store.log_event(self.t.id, conv, "sensitive_input", text)
            return ChatResult(conv, reply, lang, flags=["sensitive_input"])

        rule_reason = detect_escalation(text, self.t.escalate_topics)
        hits = self.index.search(text, k=6)
        ctx: dict = {"hits": list(hits), "products": [], "handoff": None,
                     "evidence": [self._system] + [h.chunk.text for h in hits]}

        history = self.store.history(conv, self.s.max_history_turns)
        user_block = _format_knowledge(hits)
        if page_url:
            user_block += f"\n<page>Customer is on: {page_url}</page>"
        if rule_reason:
            user_block += (f"\n<note>Rules flagged this as '{rule_reason}'. Help with what you can, then call "
                           f"handoff_to_human and tell the customer the team will continue on WhatsApp.</note>")
        user_block += f"\n<customer_message>\n{text}\n</customer_message>"
        messages = [*history, {"role": "user", "content": user_block}]

        flags: list[str] = []
        try:
            reply, stop = self._loop(messages, ctx)
            if stop == "refusal" or not reply:
                flags.append(stop or "empty")
                reply = msg(self.t, "handoff")
                ctx["handoff"] = ctx["handoff"] or ("unknown_answer", f"model stop: {stop}")
            elif lang == "ur" and not is_mostly_urdu(reply):
                flags.append("language_retry")
                messages.append({"role": "assistant", "content": reply})
                messages.append({"role": "user", "content": "Rewrite your previous reply in Urdu script only. Same facts, same numbers."})
                r2, _ = self._loop(messages, ctx)
                if r2:
                    reply = r2
        except anthropic.APIError as e:
            log.error("Claude API error: %s", e)
            flags.append("api_error")
            reply = msg(self.t, "error")
            ctx["handoff"] = ctx["handoff"] or ("other", "bot error, customer needs help")

        # Never invent prices: every money amount must come from fetched data.
        bad = unsupported_amounts(reply, "\n".join(ctx["evidence"]))
        if bad:
            flags.append("price_blocked")
            self.store.log_event(self.t.id, conv, "price_blocked", text, {"amounts": sorted(bad), "draft": reply})
            reply = msg(self.t, "price_unverified")

        handoff = None
        if ctx["handoff"] or rule_reason:
            reason, summary = ctx["handoff"] or (rule_reason, text[:200])
            handoff = Handoff(reason=reason, summary=summary,
                              whatsapp_url=self.t.whatsapp_link(f"Website chat ({conv[:8]}): {summary}"[:300]) or wa)
            self.store.log_event(self.t.id, conv, "handoff", text, {"reason": reason, "summary": summary})
            if reason == "unknown_answer":
                self.store.log_event(self.t.id, conv, "unanswered", text, {"summary": summary})
            if self.t.contact.phone_display and self.t.contact.phone_display not in reply:
                reply = reply.rstrip() + f"\nWhatsApp: {self.t.contact.phone_display}"
        elif not ctx["hits"] and not ctx["products"]:
            self.store.log_event(self.t.id, conv, "no_knowledge", text)

        self.store.add_turn(conv, self.t.id, text, reply)
        seen: set[str] = set()
        sources = []
        for h in ctx["hits"]:
            key = f"{h.chunk.source}|{h.chunk.title}"
            if key in seen:
                continue
            seen.add(key)
            sources.append({"title": h.chunk.title, "section": h.chunk.section,
                            "url": h.chunk.source if h.chunk.source.startswith("http") else None,
                            "origin": h.chunk.origin})
        return ChatResult(conv, reply, lang, needs_human=handoff is not None, handoff=handoff,
                          sources=sources[:5], products=ctx["products"][:5], flags=flags)
