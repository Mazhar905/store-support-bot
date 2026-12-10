"""Automatic ingestion of a client website, organised by section.

Two kinds of sources come from the tenant config:
  * pages:        server-rendered HTML pages (FAQ, returns, contact...). FAQ
                  JSON-LD is used when present, otherwise the page is split by
                  headings / <details> blocks.
  * json_sources: public JSON endpoints (settings, delivery areas, payment
                  methods, active promos, categories, brands). These are
                  flattened into readable "key: value" text.

Live data (product prices, stock, order status) is NOT ingested; the bot
fetches it at answer time so it is never stale.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

import httpx
from bs4 import BeautifulSoup, Tag

from app.config import JsonSource, PageSource, Tenant
from app.rag.documents import Chunk, clean_text, split_long

log = logging.getLogger(__name__)

Fetcher = Callable[[str], tuple[int, str]]

USER_AGENT = "StoreSupportBot/0.1 (+site-owner ingestion)"


def http_fetcher(timeout: float = 20.0) -> Fetcher:
    client = httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT})

    def fetch(url: str) -> tuple[int, str]:
        r = client.get(url)
        return r.status_code, r.text

    return fetch


# ---------------------------------------------------------------- HTML pages

def _faq_from_jsonld(soup: BeautifulSoup) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for s in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(s.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "FAQPage":
                for q in item.get("mainEntity", []):
                    name = q.get("name", "")
                    ans = (q.get("acceptedAnswer") or {}).get("text", "")
                    if name and ans:
                        out.append((name, ans))
    return out


def _main_node(soup: BeautifulSoup) -> Tag:
    for bad in soup(["script", "style", "noscript", "svg", "header", "footer", "nav", "form", "button"]):
        bad.decompose()
    return soup.find("main") or soup.find("article") or soup.body or soup


def _split_by_headings(node: Tag, page_title: str) -> list[tuple[str, str]]:
    """Return (title, text) blocks split at h1-h3 and <details>."""
    blocks: list[tuple[str, str]] = []
    # FAQ accordions without JSON-LD
    for det in node.find_all("details"):
        summ = det.find("summary")
        q = summ.get_text(" ", strip=True) if summ else ""
        if summ:
            summ.extract()
        a = det.get_text(" ", strip=True)
        if q and a:
            blocks.append((q, a))
        det.decompose()

    current_title = page_title
    buf: list[str] = []
    for el in node.descendants:
        if not isinstance(el, Tag):
            continue
        if el.name in ("h1", "h2", "h3"):
            if buf:
                blocks.append((current_title, "\n".join(buf)))
                buf = []
            current_title = el.get_text(" ", strip=True) or current_title
        elif el.name in ("p", "li", "td", "dd", "address"):
            # skip nested duplicates (li inside li etc.)
            if el.find_parent(["p", "li", "td", "dd"]) is not None:
                continue
            t = el.get_text(" ", strip=True)
            if t:
                buf.append(("• " if el.name == "li" else "") + t)
    if buf:
        blocks.append((current_title, "\n".join(buf)))
    return blocks


def ingest_page(tenant: Tenant, src: PageSource, fetch: Fetcher) -> list[Chunk]:
    url = tenant.url(src.path)
    status, html = fetch(url)
    if status != 200:
        log.warning("skip %s: HTTP %s", url, status)
        return []
    soup = BeautifulSoup(html, "html.parser")
    page_title = src.title or (soup.title.get_text(strip=True) if soup.title else src.path)
    chunks: list[Chunk] = []

    faqs = _faq_from_jsonld(soup)
    for q, a in faqs:
        chunks.append(Chunk(text=f"Q: {q}\nA: {a}", section=_faq_section(q, src.section),
                            title=q, source=url))

    node = _main_node(soup)
    for title, text in _split_by_headings(node, page_title):
        if faqs and any(text.strip().startswith(a[:40]) for _, a in faqs):
            continue  # already covered by JSON-LD
        for part in split_long(text):
            if len(part) < 25:
                continue
            chunks.append(Chunk(text=part, section=src.section, title=title, source=url))
    return _dedupe(chunks)


# FAQ pages mix topics; route each Q/A to the right section.
_FAQ_ROUTES = [
    ("payment", ["pay", "cod", "cash", "jazzcash", "easypaisa", "bank"]),
    ("delivery", ["deliver", "shipping", "area", "how fast"]),
    ("returns", ["return", "refund", "replace", "cancel"]),
    ("orders", ["track", "order status"]),
    ("promotions", ["discount", "promo", "coupon", "offer"]),
    ("contact", ["contact", "reach", "whatsapp", "phone"]),
    ("ordering", ["place an order", "minimum", "how do i order", "account"]),
]


def _faq_section(question: str, default: str) -> str:
    q = question.lower()
    for section, words in _FAQ_ROUTES:
        if any(w in q for w in words):
            return section
    return default


def _dedupe(chunks: list[Chunk]) -> list[Chunk]:
    seen: set[str] = set()
    out = []
    for c in chunks:
        key = c.text.lower()[:200]
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


# ---------------------------------------------------------------- JSON sources

def _flatten(value: Any, drop: set[str], prefix: str = "", depth: int = 0) -> list[str]:
    lines: list[str] = []
    if depth > 4:
        return lines
    if isinstance(value, dict):
        for k, v in value.items():
            if k in drop or v in (None, "", [], {}):
                continue
            label = f"{prefix}{k}".replace("_", " ")
            if isinstance(v, (dict, list)):
                lines += _flatten(v, drop, f"{label} > ", depth + 1)
            else:
                lines.append(f"{label}: {v}")
    elif isinstance(value, list):
        scalars = [str(v) for v in value if not isinstance(v, (dict, list))]
        if scalars:
            lines.append(f"{prefix.rstrip(' >')}: {', '.join(scalars)}")
        for i, v in enumerate(value):
            if isinstance(v, (dict, list)):
                lines += _flatten(v, drop, prefix, depth + 1)
                lines.append("")
    return lines


def ingest_json(tenant: Tenant, src: JsonSource, fetch: Fetcher) -> list[Chunk]:
    url = tenant.url(src.path)
    status, body = fetch(url)
    if status != 200:
        log.warning("skip %s: HTTP %s", url, status)
        return []
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        log.warning("skip %s: not JSON", url)
        return []
    if src.keep_keys and isinstance(data, dict):
        data = {k: data[k] for k in src.keep_keys if k in data}
    text = clean_text("\n".join(_flatten(data, set(src.drop_keys))))
    return [Chunk(text=part, section=src.section, title=src.title, source=url)
            for part in split_long(text, 1200) if len(part) > 10]


def crawl_tenant(tenant: Tenant, fetch: Fetcher | None = None) -> tuple[list[Chunk], list[dict]]:
    """Crawl every configured source. Returns (chunks, report rows)."""
    fetch = fetch or http_fetcher()
    chunks: list[Chunk] = []
    report: list[dict] = []
    for p in tenant.pages:
        try:
            got = ingest_page(tenant, p, fetch)
            report.append({"source": p.path, "section": p.section, "chunks": len(got), "ok": bool(got)})
            chunks += got
        except Exception as e:  # keep crawling other pages
            log.exception("page %s failed", p.path)
            report.append({"source": p.path, "section": p.section, "chunks": 0, "ok": False, "error": str(e)})
    for j in tenant.json_sources:
        try:
            got = ingest_json(tenant, j, fetch)
            report.append({"source": j.path, "section": j.section, "chunks": len(got), "ok": bool(got)})
            chunks += got
        except Exception as e:
            log.exception("json %s failed", j.path)
            report.append({"source": j.path, "section": j.section, "chunks": 0, "ok": False, "error": str(e)})
    return chunks, report
