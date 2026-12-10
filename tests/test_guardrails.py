from app.guardrails import detect_escalation, is_mostly_urdu, mask_pii, sensitive_input, unsupported_amounts


def test_escalation():
    assert detect_escalation("I want to talk to a human") == "human_requested"
    assert detect_escalation("my eggs arrived broken") == "complaint"
    assert detect_escalation("order abhi tak nahi aaya, ab tak nahi pohncha") == "complaint"
    assert detect_escalation("I want a refund") == "refund_or_return"
    assert detect_escalation("payment deducted twice, charged twice") == "payment_problem"
    assert detect_escalation("need 20 cartons for wholesale") == "bulk_or_wholesale"
    assert detect_escalation("what is the delivery fee?") is None
    assert detect_escalation("sent a voice note", ["voice note"]) == "topic:voice note"


def test_sensitive():
    assert sensitive_input("my card is 4111 1111 1111 1111")
    assert sensitive_input("OTP is 482913")
    assert sensitive_input("password: hunter2")
    assert not sensitive_input("order 1795684397 phone 03001234567")


def test_mask():
    m = mask_pii("call 03001234567 or a.b@gmail.com card 4111111111111111")
    assert "03001234567" not in m and "a.b@gmail.com" not in m and "4111111111111111" not in m


def test_price_guard():
    ev = '{"price": "Rs 635"} free delivery Rs 6,000 fee Rs 300'
    assert unsupported_amounts("قیمت Rs 635 ہے اور ڈیلیوری Rs 300", ev) == set()
    assert unsupported_amounts("قیمت Rs 650 ہے", ev) == {650.0}
    assert unsupported_amounts("یہ ۶۳۵ روپے کا ہے", ev) == set()
    assert unsupported_amounts("price 700 rupees", ev) == {700.0}


def test_urdu_check():
    assert is_mostly_urdu("جی، Dalda Ghee کی قیمت Rs 635 ہے۔")
    assert not is_mostly_urdu("Yes, the price is Rs 635.")
