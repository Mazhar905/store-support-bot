"""HTTP API. Any website integrates through these endpoints only.

Public (called by the website or its widget, authenticated with X-Bot-Key):
  POST /v1/{tenant}/chat
  POST /v1/{tenant}/feedback
  GET  /widget.js

Admin (X-Admin-Key):
  POST /v1/{tenant}/admin/reindex        crawl website + reload manual docs
  GET  /v1/{tenant}/admin/index          what is indexed, per section
  GET  /v1/{tenant}/admin/search?q=      test retrieval without calling Claude
  GET  /v1/{tenant}/admin/events?kind=   handoffs, unanswered, price_blocked, feedback
  GET  /v1/{tenant}/admin/conversations/{id}
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from dataclasses import asdict
from pathlib import Path
from threading import Lock

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import __version__
from app.bot import SupportBot
from app.config import Tenant, get_settings, list_tenants, load_tenant
from app.rag.build import build_index, index_path
from app.rag.index import Index
from app.storage import Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Store Support Bot", version=__version__)

# CORS: union of every tenant's allowed origins (checked again per request).
_origins = sorted({o for tid in list_tenants() for o in load_tenant(tid).allowed_origins})
app.add_middleware(CORSMiddleware, allow_origins=_origins or [], allow_methods=["GET", "POST"],
                   allow_headers=["Content-Type", "X-Bot-Key"], max_age=3600)

_bots: dict[str, SupportBot] = {}
_store: Store | None = None
_lock = Lock()


def store() -> Store:
    global _store
    if _store is None:
        _store = Store(get_settings().data_dir / "bot.sqlite3")
    return _store


def get_bot(tenant_id: str) -> SupportBot:
    with _lock:
        if tenant_id not in _bots:
            tenant = load_tenant(tenant_id)
            idx, _ = Index.load(index_path(tenant_id))
            _bots[tenant_id] = SupportBot(tenant, idx, store(), get_settings())
        return _bots[tenant_id]


def tenant_dep(tenant_id: str) -> Tenant:
    try:
        return get_bot(tenant_id).t
    except KeyError:
        raise HTTPException(404, "unknown tenant")


def public_auth(request: Request, tenant: Tenant = Depends(tenant_dep),
                x_bot_key: str | None = Header(default=None)) -> Tenant:
    if tenant.public_keys and x_bot_key not in tenant.public_keys:
        raise HTTPException(401, "invalid bot key")
    origin = request.headers.get("origin")
    if origin and tenant.allowed_origins and origin not in tenant.allowed_origins:
        raise HTTPException(403, "origin not allowed")
    return tenant


def admin_auth(tenant: Tenant = Depends(tenant_dep), x_admin_key: str | None = Header(default=None)) -> Tenant:
    key = get_settings().admin_key
    if not key or x_admin_key != key:
        raise HTTPException(401, "admin key required")
    return tenant


# ------------------------------------------------------------ rate limiting
_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request, per_minute: int = 20) -> None:
    # Behind nginx: X-Real-IP is set by the proxy and cannot be spoofed by the client.
    ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "?")
    now = time.time()
    q = _hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= per_minute:
        raise HTTPException(429, "too many messages, please wait a minute")
    q.append(now)


# ------------------------------------------------------------ models
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(default=None, max_length=64)
    page_url: str | None = Field(default=None, max_length=500)


class FeedbackIn(BaseModel):
    conversation_id: str
    helpful: bool
    comment: str | None = Field(default=None, max_length=1000)


# ------------------------------------------------------------ public routes
@app.get("/health")
def health() -> dict:
    return {"ok": True, "version": __version__, "tenants": list_tenants()}


@app.post("/v1/{tenant_id}/chat")
def chat(body: ChatIn, request: Request, tenant: Tenant = Depends(public_auth)) -> dict:
    rate_limit(request)
    res = get_bot(tenant.id).chat(body.message, body.conversation_id, body.page_url)
    out = asdict(res)
    return out


@app.post("/v1/{tenant_id}/feedback")
def feedback(body: FeedbackIn, tenant: Tenant = Depends(public_auth)) -> dict:
    store().log_event(tenant.id, body.conversation_id, "feedback", body.comment or "",
                      {"helpful": body.helpful})
    return {"ok": True}


@app.get("/widget.js")
def widget() -> FileResponse:
    return FileResponse(Path(__file__).parent / "widget" / "widget.js", media_type="application/javascript")


# ------------------------------------------------------------ admin routes
@app.post("/v1/{tenant_id}/admin/reindex")
def reindex(crawl: bool = True, tenant: Tenant = Depends(admin_auth)) -> dict:
    report = build_index(tenant, crawl=crawl)
    with _lock:
        _bots.pop(tenant.id, None)  # reload with the new index
    return report


@app.get("/v1/{tenant_id}/admin/index")
def index_info(tenant: Tenant = Depends(admin_auth)) -> dict:
    idx, meta = Index.load(index_path(tenant.id))
    return {"meta": meta, "chunks": len(idx.chunks), "sections": idx.sections()}


@app.get("/v1/{tenant_id}/admin/search")
def admin_search(q: str, section: str | None = None, tenant: Tenant = Depends(admin_auth)) -> dict:
    hits = get_bot(tenant.id).index.search(q, k=8, section=section)
    return {"query": q, "hits": [{"score": round(h.score, 2), **h.chunk.to_dict()} for h in hits]}


@app.get("/v1/{tenant_id}/admin/events")
def events(kind: str | None = None, limit: int = 100, tenant: Tenant = Depends(admin_auth)) -> dict:
    return {"events": store().events(tenant.id, kind, min(limit, 500))}


@app.get("/v1/{tenant_id}/admin/conversations/{conv_id}")
def conversation(conv_id: str, tenant: Tenant = Depends(admin_auth)) -> dict:
    return {"conversation_id": conv_id, "messages": store().conversation(conv_id)}
