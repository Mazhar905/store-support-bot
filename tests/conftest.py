import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def env(tmp_path, monkeypatch):
    tenants = tmp_path / "tenants"
    shutil.copytree(ROOT / "tenants", tenants)
    monkeypatch.setenv("BOT_TENANTS_DIR", str(tenants))
    monkeypatch.setenv("BOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BOT_ADMIN_KEY", "admin-test")
    monkeypatch.setenv("BOT_KEY_UMERSTORE", "pub-test")
    from app.config import get_settings
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def fake_fetch(url: str):
    api = json.loads((FIX / "api.json").read_text())
    path = "/" + url.split("://", 1)[1].split("/", 1)[1] if url.count("/") > 2 else "/"
    path = path.split("?")[0]
    pages = {"/faqs": "faqs.html", "/returns": "returns.html", "/contact": "contact.html"}
    if path in pages:
        return 200, (FIX / pages[path]).read_text()
    if path in api:
        return 200, json.dumps(api[path])
    return 404, ""


@pytest.fixture
def fetch():
    return fake_fetch


# ------------------------------------------------------------ fake Claude
def text_block(t):
    return SimpleNamespace(type="text", text=t)


def tool_block(name, inp, id="tu_1"):
    return SimpleNamespace(type="tool_use", name=name, input=inp, id=id)


def response(content, stop="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop)


class FakeClient:
    """Returns scripted responses and records requests."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        return self.script.pop(0)


class FakeResp:
    def __init__(self, status, data):
        self.status_code = status
        self._d = data

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeHttp:
    def __init__(self):
        self.calls = []

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        if "/api/products?" in url:
            return FakeResp(200, {"products": [
                {"id": "p1", "name": "Dalda Banaspati Ghee Pouch 1 kg", "avgPrice": 635, "discountPercent": 0, "inStock": True, "maxOrderQty": 10},
                {"id": "p2", "name": "Sufi Desi Ghee Tin 1 Kg", "avgPrice": 2599, "discountPercent": 10, "inStock": False, "maxOrderQty": 20},
            ], "pagination": {"total": 2}})
        if "/api/products/p1" in url:
            return FakeResp(200, {"id": "p1", "brand": "Dalda", "styleName": "Banaspati Ghee", "discountPercent": 0, "inStock": True,
                                  "variants": [{"option1": "1 kg", "price": 635, "qty": 1000, "isActive": True},
                                               {"option1": "5 kg", "price": 3059, "qty": 0, "isActive": True}]})
        if "/api/delivery/check-area" in url:
            return FakeResp(200, {"deliverable": True, "matched": "DHA", "suggestions": ["DHA", "Gulberg"]})
        if "/api/delivery/slots" in url:
            return FakeResp(200, {"slots": [{"dateLabel": "Thu, 10 Dec", "label": "Evening", "window": "2:30 PM – 9:00 PM", "available": True}]})
        return FakeResp(404, {})

    def post(self, url, json=None, **kw):
        self.calls.append(("POST", url, json))
        if json and json.get("orderNumber") == "1001" and json.get("emailOrPhone") in ("03001234567",):
            return FakeResp(200, {"order": {"orderNumber": "1001", "statusLabel": "Out for delivery", "total": 6390,
                                            "shippingRate": 300, "paymentMethod": "cod", "createdAt": "2026-12-09",
                                            "items": [{"name": "Eggs", "quantity": 2}], "shippingAddress": "secret"}})
        return FakeResp(404, {"error": "not found"})
