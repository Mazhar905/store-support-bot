from app.config import load_tenant
from app.rag.build import build_index, index_path
from app.rag.index import Index


def test_crawl_builds_sections(env, fetch):
    t = load_tenant("umerstore")
    rep = build_index(t, fetch=fetch)
    assert rep["ok"]
    secs = rep["sections"]
    # FAQ JSON-LD is routed into several sections, JSON feeds into theirs
    for s in ("payment", "delivery", "returns", "promotions", "contact", "ordering", "orders", "products"):
        assert s in secs, (s, secs)
    idx, meta = Index.load(index_path("umerstore"))
    text = "\n".join(c.text for c in idx.chunks)
    assert "free shipping threshold: 6000" in text
    assert "tax" not in text.lower()          # dropped noisy setting
    assert "admin" not in text.lower()
    assert "Send message" not in text          # forms removed
    assert "Shop Brands Cart" not in text      # nav removed


def test_multi_section_retrieval(env, fetch):
    build_index(load_tenant("umerstore"), fetch=fetch)
    idx, _ = Index.load(index_path("umerstore"))
    hits = idx.search("what is the delivery fee and can I pay cash on delivery?", k=6)
    secs = {h.chunk.section for h in hits}
    assert {"delivery", "payment"} <= secs


def test_roman_urdu_query(env, fetch):
    build_index(load_tenant("umerstore"), fetch=fetch)
    idx, _ = Index.load(index_path("umerstore"))
    hits = idx.search("saman kharab aaya wapas kaise hoga", k=3)
    assert hits and hits[0].chunk.section == "returns"
    hits = idx.search("delivery charges kitne hain", k=3)
    assert hits[0].chunk.section == "delivery"


def test_manual_docs_override_and_reload(env, fetch):
    t = load_tenant("umerstore")
    build_index(t, fetch=fetch)
    (t.knowledge_dir / "hours.md").write_text(
        "---\nsection: contact\ntitle: Opening hours\n---\n## Store opening hours\nWe are open every day from 9 AM to 11 PM.\n",
        encoding="utf-8")
    rep = build_index(t, crawl=False)          # manual-only reload keeps crawled chunks
    assert rep["manual_chunks"] == 1 and rep["auto_chunks"] > 5
    idx, _ = Index.load(index_path("umerstore"))
    top = idx.search("what time does the shop open", k=3)[0]
    assert top.chunk.origin == "manual" and "9 AM" in top.chunk.text
    # draft files starting with _ and README are ignored
    assert not any("Fill in" in c.text for c in idx.chunks)


def test_failed_crawl_keeps_previous_index(env, fetch):
    t = load_tenant("umerstore")
    build_index(t, fetch=fetch)
    rep = build_index(t, fetch=lambda url: (503, ""))
    assert rep["ok"] is False
    idx, _ = Index.load(index_path("umerstore"))
    assert len(idx.chunks) > 5
