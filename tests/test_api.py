from fastapi.testclient import TestClient

from tests.conftest import FakeClient, response, text_block


def client_for(env, fetch, script):
    import importlib
    import app.main as main
    importlib.reload(main)
    from app.config import load_tenant
    from app.rag.build import build_index
    build_index(load_tenant("umerstore"), fetch=fetch)
    bot = main.get_bot("umerstore")
    bot.client = FakeClient(script)
    return TestClient(main.app)


def test_chat_contract(env, fetch):
    c = client_for(env, fetch, [response([text_block("جی، ہم کیش آن ڈیلیوری لیتے ہیں۔")])])
    r = c.post("/v1/umerstore/chat", json={"message": "can I pay cash?"}, headers={"X-Bot-Key": "pub-test"})
    assert r.status_code == 200
    j = r.json()
    assert set(j) >= {"conversation_id", "reply", "language", "needs_human", "handoff", "sources", "products", "flags"}
    assert j["language"] == "ur"


def test_auth_and_origin(env, fetch):
    c = client_for(env, fetch, [])
    assert c.post("/v1/umerstore/chat", json={"message": "hi"}).status_code == 401
    r = c.post("/v1/umerstore/chat", json={"message": "hi"},
               headers={"X-Bot-Key": "pub-test", "Origin": "https://evil.example"})
    assert r.status_code == 403
    assert c.post("/v1/nope/chat", json={"message": "hi"}).status_code == 404
    assert c.get("/v1/umerstore/admin/index").status_code == 401


def test_admin(env, fetch):
    c = client_for(env, fetch, [])
    h = {"X-Admin-Key": "admin-test"}
    j = c.get("/v1/umerstore/admin/index", headers=h).json()
    assert j["chunks"] > 5 and "delivery" in j["sections"]
    j = c.get("/v1/umerstore/admin/search", params={"q": "refund"}, headers=h).json()
    assert j["hits"][0]["section"] == "returns"
    assert c.post("/v1/umerstore/admin/reindex", params={"crawl": "false"}, headers=h).json()["ok"]
    assert c.get("/v1/umerstore/admin/events", headers=h).status_code == 200
    assert c.get("/widget.js").status_code == 200
