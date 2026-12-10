"""Section-aware keyword retrieval (BM25) with Roman-Urdu / Urdu query expansion.

Why BM25 and not embeddings by default: store FAQ text is small (tens to a few
hundred chunks), questions are short and keyword-heavy ("delivery charges",
"COD"), and BM25 needs no extra API or GPU. The Index class keeps a simple
interface (build / search / save / load) so an embedding retriever can be
added later without touching the bot.

Retrieval returns results from SEVERAL sections: the best chunk of each
matching section is kept first, then the rest by score, so a question like
"delivery fee and can I pay cash" gets both delivery and payment chunks.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from app.rag.documents import Chunk

TOKEN = re.compile(r"[a-z0-9]+|[؀-ۿ]+")
STOP = set("""a an the is are am was were be been to of in on at for and or but if it its this that
with from by as do does did can could will would should i you we they me my our your us please
hi hello what how when where which who why there here any some much many get got have has had
""".split())

# Roman Urdu / Urdu words -> English search terms, plus English synonyms.
EXPAND: dict[str, list[str]] = {
    # delivery
    "deliver": ["delivery"], "delivered": ["delivery"], "shipping": ["delivery"], "ship": ["delivery"],
    "charges": ["fee"], "charge": ["fee"], "kiraya": ["delivery", "fee"],
    "pohanch": ["delivery"], "pohnch": ["delivery"], "pohnchega": ["delivery"], "aaye": ["delivery"],
    "kab": ["when", "delivery", "time"], "jaldi": ["fast", "delivery"], "area": ["areas", "deliver"],
    "ڈیلیوری": ["delivery"], "کب": ["when", "delivery"],
    # payment
    "pay": ["payment"], "paisay": ["payment"], "paise": ["payment"], "cash": ["cod", "payment"],
    "cod": ["cash", "delivery", "payment"], "jazzcash": ["payment", "online"], "easypaisa": ["payment", "online"],
    "card": ["payment"], "online": ["payment"], "ادائیگی": ["payment"],
    # returns / refund / cancel
    "return": ["returns", "refund"], "wapas": ["return", "refund"], "wapis": ["return", "refund"],
    "refund": ["returns", "refund"], "cancel": ["cancellation", "cancel"], "kharab": ["damaged", "return"],
    "damaged": ["return", "replace"], "toota": ["damaged"], "ghalat": ["wrong", "item"], "galat": ["wrong", "item"],
    "expired": ["expired", "return"], "replace": ["replacement", "return"], "واپس": ["return"],
    # orders / tracking
    "track": ["tracking", "order", "status"], "status": ["order", "track"], "order": ["order"],
    "mera": [], "kahan": ["where", "track"],
    # promotions
    "discount": ["promo", "offer", "discount"], "promo": ["promo", "code", "discount"], "coupon": ["promo", "code"],
    "offer": ["discount", "promo"], "sale": ["discount"], "save10": ["promo", "discount"], "رعایت": ["discount"],
    # ordering
    "minimum": ["minimum", "order"], "kam": ["minimum"], "account": ["sign", "account"], "login": ["sign", "account"],
    "signup": ["account"], "otp": ["account", "sign"],
    # contact
    "contact": ["contact", "whatsapp", "phone"], "number": ["phone", "whatsapp"], "address": ["address", "store"],
    "shop": ["store"], "dukan": ["store", "address"], "timing": ["hours", "open"], "time": ["hours"],
    "khula": ["open", "hours"], "band": ["closed", "hours"], "rabta": ["contact"], "رابطہ": ["contact"],
    # products
    "price": ["price"], "rate": ["price"], "qeemat": ["price"], "keemat": ["price"], "kitne": ["price"],
    "kitna": ["price"], "available": ["stock", "available"], "milega": ["available"], "stock": ["available"],
    "brand": ["brands"], "category": ["categories"], "قیمت": ["price"],
}

SECTION_HINTS: dict[str, list[str]] = {
    "delivery": ["delivery", "fee", "areas", "deliver", "slot", "lahore", "free"],
    "payment": ["payment", "cod", "cash", "jazzcash", "easypaisa", "bank", "online"],
    "returns": ["return", "returns", "refund", "replace", "replacement", "damaged", "wrong", "cancel", "cancellation", "expired"],
    "orders": ["track", "tracking", "status", "order"],
    "promotions": ["promo", "discount", "code", "offer", "save10"],
    "ordering": ["minimum", "account", "sign", "checkout", "guest", "cart"],
    "contact": ["contact", "whatsapp", "phone", "email", "address", "hours", "open", "store"],
    "products": ["brands", "categories", "available", "price", "stock"],
    "policies": ["privacy", "terms", "data"],
    "about": ["about"],
}


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP and len(t) > 1]


def expand(tokens: list[str]) -> list[str]:
    out = list(tokens)
    for t in tokens:
        out += EXPAND.get(t, [])
        if t.endswith("s") and len(t) > 4:
            out.append(t[:-1])
    return out


def guess_sections(query: str) -> list[str]:
    toks = set(expand(tokenize(query)))
    scored = [(sum(1 for h in hints if h in toks), s) for s, hints in SECTION_HINTS.items()]
    return [s for n, s in sorted(scored, reverse=True) if n > 0]


@dataclass
class Hit:
    chunk: Chunk
    score: float


class Index:
    k1 = 1.4
    b = 0.75

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.docs = [tokenize(f"{c.title} {c.title} {c.text}") for c in chunks]
        self.df: Counter = Counter()
        for d in self.docs:
            self.df.update(set(d))
        self.avgdl = (sum(len(d) for d in self.docs) / len(self.docs)) if self.docs else 1.0
        self.tf = [Counter(d) for d in self.docs]

    def _bm25(self, q: list[str], i: int) -> float:
        n = len(self.docs)
        dl = len(self.docs[i])
        s = 0.0
        for t in q:
            f = self.tf[i].get(t)
            if not f:
                continue
            idf = math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
            s += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
        return s

    def search(self, query: str, k: int = 6, section: str | None = None, min_score: float = 0.5) -> list[Hit]:
        q = expand(tokenize(query))
        if not q or not self.chunks:
            return []
        wanted = guess_sections(query)
        hits: list[Hit] = []
        for i, c in enumerate(self.chunks):
            if section and c.section != section:
                continue
            s = self._bm25(q, i)
            if s <= 0:
                continue
            if c.section in wanted[:2]:
                s *= 1.25
            s *= c.priority
            hits.append(Hit(c, s))
        hits = [h for h in hits if h.score >= min_score]
        hits.sort(key=lambda h: h.score, reverse=True)
        # Diversity: best chunk of each section first, then the rest.
        by_section: dict[str, list[Hit]] = defaultdict(list)
        for h in hits:
            by_section[h.chunk.section].append(h)
        firsts = sorted((v[0] for v in by_section.values()), key=lambda h: h.score, reverse=True)
        picked = firsts[:k]
        ids = {h.chunk.id for h in picked}
        for h in hits:
            if len(picked) >= k:
                break
            if h.chunk.id not in ids:
                picked.append(h)
                ids.add(h.chunk.id)
        picked.sort(key=lambda h: h.score, reverse=True)
        return picked

    def sections(self) -> dict[str, int]:
        return dict(Counter(c.section for c in self.chunks))

    # ------------------------------------------------------------ persistence
    def save(self, path: Path, meta: dict | None = None) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"meta": meta or {}, "chunks": [c.to_dict() for c in self.chunks]}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> tuple["Index", dict]:
        if not path.exists():
            return cls([]), {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        return cls([Chunk(**c) for c in payload.get("chunks", [])]), payload.get("meta", {})
