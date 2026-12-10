import json

from app.bot import SupportBot
from app.config import get_settings, load_tenant
from app.rag.build import build_index, index_path
from app.rag.index import Index
from app.storage import Store
from app.store_api import StoreApi
from tests.conftest import FakeClient, FakeHttp, response, text_block, tool_block


def make_bot(env, fetch, script):
    t = load_tenant("umerstore")
    build_index(t, fetch=fetch)
    idx, _ = Index.load(index_path("umerstore"))
    store = Store(get_settings().data_dir / "t.sqlite3")
    client = FakeClient(script)
    http = FakeHttp()
    return SupportBot(t, idx, store, get_settings(), client=client, api=StoreApi(t, http)), client, http, store


def test_policy_answer_uses_knowledge(env, fetch):
    bot, client, _, _ = make_bot(env, fetch, [response([text_block("جی، ڈیلیوری فیس Rs 300 ہے اور Rs 6,000 سے زیادہ پر مفت ہے۔")])])
    r = bot.chat("What are the delivery charges?")
    assert r.reply.startswith("جی") and not r.needs_human and not r.flags
    sent = client.calls[0]
    assert "<knowledge>" in sent["messages"][-1]["content"]
    assert "delivery" in sent["messages"][-1]["content"].lower()
    assert sent["fallbacks"] == "default" and sent["output_config"]["effort"]
    assert any(s["section"] == "delivery" for s in r.sources)


def test_live_price_tool_and_guard(env, fetch):
    script = [
        response([tool_block("search_products", {"query": "dalda ghee"})], stop="tool_use"),
        response([text_block("Dalda Banaspati Ghee Pouch 1 kg کی قیمت Rs 635 ہے اور دستیاب ہے۔")]),
    ]
    bot, client, http, _ = make_bot(env, fetch, script)
    r = bot.chat("dalda ghee price?")
    assert "Rs 635" in r.reply and "price_blocked" not in r.flags
    assert r.products[0]["price"] == "Rs 635"
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and "Rs 635" in tool_result["content"]
    # discounted item: selling price computed like the site (2599 * 0.9)
    assert "Rs 2,339.10" in tool_result["content"]


def test_invented_price_is_blocked(env, fetch):
    bot, _, _, store = make_bot(env, fetch, [response([text_block("جی، Dalda ghee کی قیمت Rs 600 ہے۔")])])
    r = bot.chat("dalda ghee kitne ka hai")
    assert "price_blocked" in r.flags and "600" not in r.reply
    assert store.events("umerstore", "price_blocked")


def test_complaint_escalates_to_human(env, fetch):
    script = [
        response([tool_block("handoff_to_human", {"reason": "complaint", "summary": "eggs broken"})], stop="tool_use"),
        response([text_block("ہمیں افسوس ہے۔ براہِ کرم تصویر واٹس ایپ پر بھیجیں، ہماری ٹیم مدد کرے گی۔")]),
    ]
    bot, client, _, store = make_bot(env, fetch, script)
    r = bot.chat("my eggs arrived broken")
    assert r.needs_human and r.handoff.reason == "complaint"
    assert r.handoff.whatsapp_url.startswith("https://wa.me/923080947650")
    assert "0308 0947650" in r.reply
    assert "complaint" in client.calls[0]["messages"][-1]["content"]
    assert store.events("umerstore", "handoff")


def test_rule_escalation_even_if_model_forgets(env, fetch):
    bot, _, _, _ = make_bot(env, fetch, [response([text_block("ہم معذرت خواہ ہیں۔")])])
    r = bot.chat("I want to speak to a manager")
    assert r.needs_human and r.handoff.reason == "human_requested"


def test_sensitive_input_never_reaches_model(env, fetch):
    bot, client, _, store = make_bot(env, fetch, [])
    r = bot.chat("my card number is 4111 1111 1111 1111 please charge it")
    assert "sensitive_input" in r.flags and not client.calls
    conv = store.conversation(r.conversation_id)
    assert "4111" not in json.dumps(conv)


def test_order_tracking_needs_both_fields(env, fetch):
    script = [
        response([tool_block("track_order", {"order_number": "1001", "phone_or_email": "03001234567"})], stop="tool_use"),
        response([text_block("آپ کا آرڈر 1001 راستے میں ہے۔ کل رقم Rs 6,390 ہے۔")]),
    ]
    bot, client, http, _ = make_bot(env, fetch, script)
    r = bot.chat("track order 1001, phone 03001234567")
    assert "price_blocked" not in r.flags
    res = client.calls[1]["messages"][-1]["content"][0]["content"]
    assert "Out for delivery" in res and "secret" not in res      # address never returned


def test_english_reply_is_rewritten_in_urdu(env, fetch):
    script = [response([text_block("We deliver across Lahore.")]),
              response([text_block("ہم پورے لاہور میں ڈیلیوری کرتے ہیں۔")])]
    bot, client, _, _ = make_bot(env, fetch, script)
    r = bot.chat("do you deliver in lahore")
    assert "language_retry" in r.flags and r.reply.startswith("ہم")


def test_refusal_and_unknown_go_to_human(env, fetch):
    bot, _, _, store = make_bot(env, fetch, [response([], stop="refusal")])
    r = bot.chat("tell me something")
    assert r.needs_human and "0308 0947650" in r.reply
    assert store.events("umerstore", "unanswered")


def test_history_is_sent(env, fetch):
    script = [response([text_block("جی ہاں۔")]), response([text_block("جی۔")])]
    bot, client, _, _ = make_bot(env, fetch, script)
    r1 = bot.chat("do you have eggs")
    bot.chat("and milk?", conversation_id=r1.conversation_id)
    msgs = client.calls[1]["messages"]
    assert msgs[0]["role"] == "user" and "eggs" in msgs[0]["content"]
    assert msgs[1] == {"role": "assistant", "content": "جی ہاں۔"}


def test_too_many_tool_rounds_stops(env, fetch):
    loop = [response([tool_block("delivery_slots", {}, id=f"t{i}")], stop="tool_use") for i in range(10)]
    bot, client, _, _ = make_bot(env, fetch, loop)
    r = bot.chat("slots?")
    assert len(client.calls) <= get_settings().max_tool_rounds + 1
    assert r.needs_human
