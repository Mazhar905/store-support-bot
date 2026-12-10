from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field

# Sections every store tenant is organised by. Manual docs may add their own.
SECTIONS = [
    "ordering",      # how to order, account, checkout, minimum order
    "delivery",      # areas, fee, free delivery threshold, timing
    "payment",       # COD, JazzCash/EasyPaisa, bank transfer
    "returns",       # returns, refunds, cancellation, damaged items
    "orders",        # tracking, order status
    "promotions",    # promo codes, discounts, offers
    "products",      # categories, brands, what we sell
    "contact",       # phone, WhatsApp, email, address, hours
    "about",         # about the store
    "policies",      # terms, privacy
    "general",
]


@dataclass
class Chunk:
    text: str
    section: str
    title: str
    source: str              # url or file path
    origin: str = "auto"     # "auto" (crawled) or "manual" (Mazhar's docs)
    priority: float = 1.0    # manual docs get a boost
    id: str = field(default="")

    def __post_init__(self) -> None:
        if not self.id:
            h = hashlib.sha1(f"{self.source}|{self.title}|{self.text}".encode()).hexdigest()[:12]
            self.id = f"{self.section}-{h}"

    def to_dict(self) -> dict:
        return asdict(self)


def clean_text(text: str) -> str:
    text = text.replace(" ", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def split_long(text: str, max_chars: int = 900) -> list[str]:
    """Split on paragraph then sentence boundaries so chunks stay readable."""
    text = clean_text(text)
    if len(text) <= max_chars:
        return [text] if text else []
    parts: list[str] = []
    buf = ""
    for para in re.split(r"\n\n+|(?<=[.!?۔])\s+", text):
        if len(buf) + len(para) + 1 > max_chars and buf:
            parts.append(buf.strip())
            buf = ""
        buf += para + " "
    if buf.strip():
        parts.append(buf.strip())
    return parts
