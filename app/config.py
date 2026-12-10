"""Global settings and per-client (tenant) configuration.

Each client website is a "tenant": a folder under BOT_TENANTS_DIR with a
config.yaml (site URL, contact details, which pages / JSON endpoints to
ingest, live-lookup endpoints) and a knowledge/ folder of hand-written docs.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class Settings(BaseModel):
    model: str = Field(default_factory=lambda: os.getenv("BOT_MODEL", "claude-opus-5-5"))
    effort: str = Field(default_factory=lambda: os.getenv("BOT_EFFORT", "low"))
    data_dir: Path = Field(default_factory=lambda: Path(os.getenv("BOT_DATA_DIR", "./data")))
    tenants_dir: Path = Field(default_factory=lambda: Path(os.getenv("BOT_TENANTS_DIR", "./tenants")))
    admin_key: str = Field(default_factory=lambda: os.getenv("BOT_ADMIN_KEY", ""))
    max_history_turns: int = 8
    max_tool_rounds: int = 4


@lru_cache
def get_settings() -> Settings:
    return Settings()


class PageSource(BaseModel):
    path: str
    section: str
    title: str | None = None


class JsonSource(BaseModel):
    path: str
    section: str
    title: str
    # Optional list of top-level keys to keep (others are dropped). Empty = keep all.
    keep_keys: list[str] = []
    # Keys never to ingest (secrets, internal ids)
    drop_keys: list[str] = ["id", "createdAt", "updatedAt", "secret", "token", "apiKey", "password"]


class LiveApi(BaseModel):
    """Endpoints the bot calls at answer time (never cached into RAG)."""
    product_search: str | None = None   # GET, {q} placeholder
    product_detail: str | None = None   # GET, {id} placeholder
    order_track: str | None = None      # POST {orderNumber, emailOrPhone}
    delivery_check: str | None = None   # GET, {q} placeholder
    delivery_slots: str | None = None   # GET
    product_url: str | None = None      # public product page, {id} placeholder


class Contact(BaseModel):
    whatsapp: str | None = None          # digits with country code, e.g. 923080947650
    phone_display: str | None = None
    email: str | None = None
    address: str | None = None
    hours: str | None = None


class Tenant(BaseModel):
    id: str
    name: str
    name_urdu: str | None = None
    base_url: str
    public_keys: list[str] = []           # keys the website widget sends as X-Bot-Key
    allowed_origins: list[str] = []
    reply_language: str = "ur"            # "ur" = Urdu script, "roman_ur" = Roman Urdu
    currency_label: str = "Rs"
    contact: Contact = Contact()
    pages: list[PageSource] = []
    json_sources: list[JsonSource] = []
    live: LiveApi = LiveApi()
    # Extra facts the owner wants in the system prompt (short, always true)
    policy_notes: list[str] = []
    # Topics that must always go to a human
    escalate_topics: list[str] = []

    @property
    def dir(self) -> Path:
        return get_settings().tenants_dir / self.id

    @property
    def knowledge_dir(self) -> Path:
        return self.dir / "knowledge"

    def whatsapp_link(self, text: str | None = None) -> str | None:
        if not self.contact.whatsapp:
            return None
        from urllib.parse import quote
        url = f"https://wa.me/{self.contact.whatsapp}"
        return f"{url}?text={quote(text)}" if text else url

    def url(self, path: str) -> str:
        return self.base_url.rstrip("/") + "/" + path.lstrip("/")


def load_tenant(tenant_id: str) -> Tenant:
    path = get_settings().tenants_dir / tenant_id / "config.yaml"
    if not path.exists():
        raise KeyError(tenant_id)
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw.setdefault("id", tenant_id)
    # Allow secrets from env: BOT_KEY_<TENANT> adds a public key without committing it
    env_key = os.getenv(f"BOT_KEY_{tenant_id.upper()}")
    if env_key:
        raw.setdefault("public_keys", []).append(env_key)
    return Tenant(**raw)


def list_tenants() -> list[str]:
    root = get_settings().tenants_dir
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if (p / "config.yaml").exists())
