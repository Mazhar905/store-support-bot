"""Safety checks that run outside the model, so they hold even if the model slips.

* detect_escalation: topics that must reach a human (complaints, refunds,
  payment problems, explicit "talk to a person", abuse, bulk orders...).
* sensitive_input: card numbers, CVV, OTP codes, passwords -> never stored,
  customer is told not to share them.
* unsupported_amounts: every money amount in the reply must appear in data
  the bot fetched this turn (live API or knowledge). Otherwise the reply is
  replaced. This is the "never invent prices" rule enforced in code.
* mask_pii: phone / email / card masking for logs.
"""
from __future__ import annotations

import re

URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

ESCALATION_RULES: list[tuple[str, list[str]]] = [
    ("human_requested", [
        r"\b(talk|speak|chat)\s+(to|with)\s+(a\s+)?(human|person|agent|someone|manager|owner|representative|staff)\b",
        r"\b(real|live)\s+(person|agent|human)\b", r"\bcustomer\s+(care|service)\s+(number|agent)\b",
        r"\binsaan\b", r"\bbanday?\s+se\b", r"\bkisi\s+se\s+baat\b", r"\bmanager\b", r"انسان", r"بندے",
    ]),
    ("complaint", [
        r"\bcomplain", r"\bshikayat\b", r"شکایت", r"\bnot\s+(received|delivered|arrived)\b", r"\bnever\s+(came|arrived)\b",
        r"\b(damaged|broken|spoil(ed|t)|rotten|leak(ed|ing)?|expired|stale)\b", r"\bkharab\b", r"\btoot[ai]\b",
        r"\bwrong\s+(item|product|order)\b", r"\b(ghalat|galat)\b", r"\bmissing\s+(item|product)", r"\bkam\s+aaya\b",
        r"\blate\s+(order|delivery)\b", r"\bstill\s+(waiting|not)\b", r"\bab\s+tak\s+nahi\b",
        r"\brude\b", r"\bbad\s+(service|experience)\b",
    ]),
    ("refund_or_return", [r"\brefund", r"\bmoney\s+back\b", r"\bpaise?\s+wapa?s\b", r"\breturn\s+(this|my|the|an?)\b"]),
    ("payment_problem", [
        r"\b(charged|deducted|paid)\s+(twice|double|two\s+times)\b", r"\bpayment\s+(failed|issue|problem|stuck)\b",
        r"\bpaise?\s+(kat|cut)\b", r"\bamount\s+deducted\b", r"\bsent\s+(money|payment)\b",
    ]),
    ("bulk_or_wholesale", [r"\b(bulk|wholesale|dozens?\s+of|carton|cartons|business\s+order|catering)\b"]),
    ("legal_or_threat", [r"\b(lawyer|court|police|consumer\s+court|legal\s+action|fraud|scam)\b"]),
    ("abuse", [r"\b(fuck|shit|bastard|idiot|stupid)\b", r"\b(gaand|chutiya|harami|kutt[ae]|bhenchod|madarchod)\b"]),
]

CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
OTP = re.compile(r"\b(otp|cvv|cvc|pin|password|passcode|code)\b\D{0,15}\d{3,8}\b", re.I)
PASSWORD = re.compile(r"\b(password|pass)\s*(is|:|=)\s*\S+", re.I)
PHONE = re.compile(r"(?:\+?92|0)\s?3\d{2}[\s-]?\d{7}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

AMOUNT = re.compile(
    r"(?:(?:rs\.?|pkr|روپے|روپیہ|روپ)\s*([0-9][0-9,]*(?:\.\d+)?))|(?:([0-9][0-9,]*(?:\.\d+)?)\s*(?:rs\.?|pkr|روپے|روپیہ|rupees?))",
    re.I,
)


def detect_escalation(text: str, extra_topics: list[str] | None = None) -> str | None:
    t = text.lower()
    for reason, patterns in ESCALATION_RULES:
        if any(re.search(p, t) for p in patterns):
            return reason
    for topic in extra_topics or []:
        if topic.lower() in t:
            return f"topic:{topic}"
    return None


def sensitive_input(text: str) -> bool:
    digits_only = CARD.search(text)
    if digits_only and len(re.sub(r"\D", "", digits_only.group())) >= 13:
        return True
    return bool(OTP.search(text) or PASSWORD.search(text))


def mask_pii(text: str) -> str:
    text = CARD.sub(lambda m: "[card]" if len(re.sub(r"\D", "", m.group())) >= 13 else m.group(), text)
    text = PASSWORD.sub(r"\1 [hidden]", text)
    text = OTP.sub(lambda m: m.group(1) + " [hidden]", text)
    text = PHONE.sub(lambda m: m.group()[:4] + "*****" + m.group()[-2:], text)
    text = EMAIL.sub(lambda m: m.group()[0] + "***@" + m.group().split("@")[1], text)
    return text


def _norm_amount(s: str) -> float | None:
    try:
        return round(float(s.translate(URDU_DIGITS).replace(",", "")), 2)
    except ValueError:
        return None


def amounts_in(text: str) -> set[float]:
    text = text.translate(URDU_DIGITS)
    out: set[float] = set()
    for m in AMOUNT.finditer(text):
        v = _norm_amount(m.group(1) or m.group(2))
        if v is not None:
            out.add(v)
    return out


def all_numbers_in(text: str) -> set[float]:
    text = text.translate(URDU_DIGITS)
    out: set[float] = set()
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", text):
        v = _norm_amount(m.group())
        if v is not None:
            out.add(v)
    return out


def unsupported_amounts(reply: str, evidence: str) -> set[float]:
    """Money amounts in the reply that do not appear anywhere in the evidence."""
    allowed = all_numbers_in(evidence)
    return {a for a in amounts_in(reply) if a not in allowed}


def is_mostly_urdu(text: str) -> bool:
    """True when the reply is written in Urdu. Product and brand names stay in
    Latin letters, so a reply with several Urdu words passes even when the
    product names are long."""
    urdu_words = re.findall(r"[؀-ۿ]+", text)
    latin_words = re.findall(r"[A-Za-z]+", text)
    if not latin_words:
        return True
    return len(urdu_words) >= 3 or len(urdu_words) >= len(latin_words)
