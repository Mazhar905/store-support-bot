"""Live lookups against the client website's public API.

Prices, stock, order status and delivery slots change all the time, so the
bot never answers them from the RAG index. It calls these functions, and the
guardrail only lets a price into the reply if it came from one of them.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Protocol

import httpx
from urllib.parse import quote

from app.config import Tenant

log = logging.getLogger(__name__)


class Http(Protocol):
    def get(self, url: str, **kw: Any) -> Any: ...
    def post(self, url: str, **kw: Any) -> Any: ...


def default_http() -> httpx.Client:
    return httpx.Client(timeout=10.0, follow_redirects=True,
                        headers={"User-Agent": "StoreSupportBot/0.1"})


def _money(x: float) -> str:
    x = round(float(x), 2)
    return f"{int(x):,}" if x == int(x) else f"{x:,.2f}"


def selling_price(price: float | None, discount_percent: float | None) -> float:
    """Same rule as the Umer Store site: price * (1 - discount%), rounded to paisa."""
    if not price or price <= 0:
        return 0.0
    d = min(100.0, max(0.0, float(discount_percent or 0)))
    return round(price * (1 - d / 100), 2)


class StoreApi:
    def __init__(self, tenant: Tenant, http: Http | None = None):
        self.t = tenant
        self.http = http or default_http()

    # ------------------------------------------------------------ products
    def search_products(self, query: str, limit: int = 5) -> dict:
        if not self.t.live.product_search:
            return {"error": "product search not configured"}
        url = self.t.url(self.t.live.product_search.replace("{q}", quote(query)))
        url = re.sub(r"limit=\d+", f"limit={limit}", url)
        try:
            r = self.http.get(url)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            log.warning("product search failed: %s", e)
            return {"error": "product search is unavailable right now"}
        items = []
        for p in (data.get("products") or [])[:limit]:
            sell = selling_price(p.get("avgPrice"), p.get("discountPercent"))
            item = {
                "id": p.get("id"),
                "name": p.get("name") or p.get("styleName"),
                "price": f"{self.t.currency_label} {_money(sell)}" if sell else None,
                "in_stock": bool(p.get("inStock")),
                "max_per_order": p.get("maxOrderQty"),
            }
            if p.get("discountPercent"):
                item["regular_price"] = f"{self.t.currency_label} {_money(p['avgPrice'])}"
                item["discount_percent"] = round(float(p["discountPercent"]), 1)
            if self.t.live.product_url and p.get("id"):
                item["url"] = self.t.url(self.t.live.product_url.replace("{id}", str(p["id"])))
            items.append(item)
        total = (data.get("pagination") or {}).get("total")
        return {"query": query, "results": items, "total_matches": total,
                "note": "Prices are live from the website. 'from' price applies when sizes differ."}

    def product_detail(self, product_id: str) -> dict:
        if not self.t.live.product_detail:
            return {"error": "product detail not configured"}
        try:
            r = self.http.get(self.t.url(self.t.live.product_detail.replace("{id}", product_id)))
            if r.status_code == 404:
                return {"error": "product not found"}
            r.raise_for_status()
            p = r.json()
        except Exception as e:
            log.warning("product detail failed: %s", e)
            return {"error": "product details are unavailable right now"}
        disc = p.get("discountPercent") or 0
        variants = []
        for v in p.get("variants") or []:
            if not v.get("isActive", True):
                continue
            label = " / ".join(x for x in (v.get("option1"), v.get("option2"), v.get("option3")) if x)
            sell = selling_price(v.get("price"), disc)
            variants.append({
                "option": label or "standard",
                "price": f"{self.t.currency_label} {_money(sell)}" if sell else None,
                "in_stock": (v.get("qty") or 0) > 0,
            })
        out = {
            "id": p.get("id"),
            "name": " ".join(x for x in (p.get("brand"), p.get("styleName") or p.get("title")) if x),
            "category": p.get("category"),
            "in_stock": bool(p.get("inStock")),
            "max_per_order": p.get("maxOrderQty"),
            "variants": variants,
        }
        if not variants:
            sell = selling_price(p.get("avgPrice"), disc)
            out["price"] = f"{self.t.currency_label} {_money(sell)}" if sell else None
        if self.t.live.product_url:
            out["url"] = self.t.url(self.t.live.product_url.replace("{id}", str(p.get("id"))))
        return out

    # ------------------------------------------------------------ orders
    def track_order(self, order_number: str, phone_or_email: str) -> dict:
        if not self.t.live.order_track:
            return {"error": "order tracking not configured"}
        try:
            r = self.http.post(self.t.url(self.t.live.order_track),
                               json={"orderNumber": order_number.strip(), "emailOrPhone": phone_or_email.strip()})
        except Exception as e:
            log.warning("track failed: %s", e)
            return {"error": "order tracking is unavailable right now"}
        if r.status_code == 404:
            return {"found": False, "message": "No order matches that order number and phone/email."}
        if r.status_code == 429:
            return {"error": "too many attempts, ask the customer to try later or contact WhatsApp"}
        if r.status_code >= 400:
            return {"found": False, "message": "Could not verify that order."}
        o = (r.json() or {}).get("order") or {}
        # Only customer-safe fields. Never return address/phone back.
        return {
            "found": True,
            "order_number": o.get("orderNumber"),
            "status": o.get("statusLabel") or o.get("status"),
            "status_detail": o.get("statusDescription"),
            "placed_at": o.get("createdAt"),
            "total": f"{self.t.currency_label} {_money(o['total'])}" if o.get("total") is not None else None,
            "delivery_fee": f"{self.t.currency_label} {_money(o['shippingRate'])}" if o.get("shippingRate") is not None else None,
            "payment_method": o.get("paymentMethod"),
            "items": [
                {"name": i.get("name") or i.get("productName"), "qty": i.get("quantity")}
                for i in (o.get("items") or [])[:30]
            ],
        }

    # ------------------------------------------------------------ delivery
    def check_delivery_area(self, area: str) -> dict:
        if not self.t.live.delivery_check:
            return {"error": "delivery check not configured"}
        try:
            r = self.http.get(self.t.url(self.t.live.delivery_check.replace("{q}", quote(area))))
            r.raise_for_status()
            d = r.json()
        except Exception as e:
            log.warning("delivery check failed: %s", e)
            return {"error": "delivery check is unavailable right now"}
        return {"area": area, "deliverable": d.get("deliverable"), "matched": d.get("matched"),
                "message": d.get("message"), "example_areas": (d.get("suggestions") or [])[:8]}

    def delivery_slots(self) -> dict:
        path = self.t.live.delivery_slots
        if not path:
            return {"error": "delivery slots not configured"}
        try:
            r = self.http.get(self.t.url(path))
            r.raise_for_status()
            d = r.json()
        except Exception as e:
            log.warning("slots failed: %s", e)
            return {"error": "delivery slots are unavailable right now"}
        return {"slots": [
            {"date": s.get("dateLabel"), "slot": s.get("label"), "window": s.get("window"),
             "available": s.get("available"), "reason": s.get("reason")}
            for s in (d.get("slots") or [])[:6]
        ]}
