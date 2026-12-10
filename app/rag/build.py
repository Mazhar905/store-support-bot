"""Build (or rebuild) a tenant's knowledge index: crawl + manual docs."""
from __future__ import annotations

import time
from pathlib import Path

from app.config import Tenant, get_settings
from app.rag.crawler import Fetcher, crawl_tenant
from app.rag.index import Index
from app.rag.manual import load_manual


def index_path(tenant_id: str) -> Path:
    return get_settings().data_dir / tenant_id / "index.json"


def build_index(tenant: Tenant, fetch: Fetcher | None = None, crawl: bool = True) -> dict:
    """Crawl the website (unless crawl=False, which keeps the last crawl) and
    merge manual knowledge. Returns a report."""
    path = index_path(tenant.id)
    auto_chunks = []
    report: list[dict] = []
    if crawl:
        auto_chunks, report = crawl_tenant(tenant, fetch)
    else:
        old, _ = Index.load(path)
        auto_chunks = [c for c in old.chunks if c.origin == "auto"]
    if crawl and not auto_chunks:
        # Never wipe a working index because the site was unreachable.
        old, meta = Index.load(path)
        if old.chunks:
            return {"ok": False, "error": "crawl returned nothing; kept previous index",
                    "sources": report, "previous_built_at": meta.get("built_at")}
    manual = load_manual(tenant.knowledge_dir)
    idx = Index(auto_chunks + manual)
    meta = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "auto_chunks": len(auto_chunks),
        "manual_chunks": len(manual),
        "sections": idx.sections(),
        "sources": report,
    }
    idx.save(path, meta)
    return {"ok": True, **meta}
