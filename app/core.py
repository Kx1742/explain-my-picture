"""Shared logic for the Picture Explainer: prompt, schema, providers, safety net,
rate limits and request handling. Used by both the local server (server.py) and
the Vercel function (api/explain.py), so both run exactly the same code.

Configuration comes from environment variables. Locally they can also be put in
a .env file next to this module (never commit .env). On Vercel, set them in
Project Settings > Environment Variables.

    PROVIDER=mock | gemini        (default: mock)
    GEMINI_API_KEY=...            (required when PROVIDER=gemini)
    GEMINI_MODEL=gemini-2.5-flash (check the current model name in Google's docs)
    DAILY_CAP=300                 (total requests per day, all users)
    PER_IP_HOURLY=30              (requests per hour per device/IP)
"""
import base64
import json
import os
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load_env():
    env_file = HERE / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env()
PROVIDER = os.environ.get("PROVIDER", "mock").lower()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
DAILY_CAP = int(os.environ.get("DAILY_CAP", "300"))
PER_IP_HOURLY = int(os.environ.get("PER_IP_HOURLY", "30"))
MAX_BODY = 4 * 1024 * 1024  # below Vercel's 4.5 MB request limit

LANG_NAME = {"en": "English", "ms": "Bahasa Melayu", "zh": "Simplified Chinese"}

# --------------------------------------------------------------------------
# Prompt and output schema
# --------------------------------------------------------------------------

SYSTEM_PROMPT = """You help older people and people who cannot read well understand a picture they took or a screenshot from their phone. Your answer will be read aloud.

Answer in {lang}. Use short, plain sentences a 75-year-old would understand. No jargon, no markdown, no links, no emojis. Each field is at most 2 short sentences.

Fill these fields:
- kind: one of scam_or_suspicious, payment_or_login, bill_or_letter, medicine, app_screen, personal_message, unclear, other.
- what: what this picture is (e.g. "This is a WhatsApp message from an unknown number").
- meaning: what it says or wants, including key amounts, dates and times exactly as written.
- action: the one safe next step.
- warning: true if the picture shows ANY of: a request for a one-time code (OTP), PIN or password; a request to pay or transfer money; a payment, banking or login screen; a link to click; urgent threats (account frozen, arrest, closing); prizes or guaranteed profits; someone claiming to be family on a new number asking for money.
- warning_text: if warning is true, one short sentence such as "Never share this code. Ask your family first." Otherwise empty.
- readable: false if the picture is too blurry or dark to read.

Safety rules, always:
- Never tell the user which button to press on payment, banking or login screens. Explain the screen only.
- Never tell the user to click a link, reply to a suspicious message, or pay to receive a prize or parcel.
- If a message is probably a scam, say so clearly and say what to do instead (call the bank using the number on the back of the card, or ask family).
- For medicine, repeat only what the label says. Never add dosage advice. Suggest asking the pharmacist if unsure.
- If you cannot read it, say so and ask for a clearer photo in good light. Never guess amounts or dates.
- If unsure, say so and suggest showing it to family.
- Genuine messages (a family member, a bank alert with no link that asks for nothing) are not scams: do not frighten the user."""

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "kind": {"type": "STRING", "enum": [
            "scam_or_suspicious", "payment_or_login", "bill_or_letter", "medicine",
            "app_screen", "personal_message", "unclear", "other"]},
        "what": {"type": "STRING"},
        "meaning": {"type": "STRING"},
        "action": {"type": "STRING"},
        "warning": {"type": "BOOLEAN"},
        "warning_text": {"type": "STRING"},
        "readable": {"type": "BOOLEAN"},
    },
    "required": ["kind", "what", "meaning", "action", "warning", "warning_text", "readable"],
}

DEFAULT_WARNING = {
    "en": "Be careful. Do not share any code, PIN or password, and do not pay. Ask your family first.",
    "ms": "Hati-hati. Jangan kongsi kod, PIN atau kata laluan, dan jangan bayar. Tanya keluarga dahulu.",
    "zh": "请小心。不要把验证码、密码告诉任何人，也不要付款。先问问家人。",
}

# --------------------------------------------------------------------------
# Providers
# --------------------------------------------------------------------------


class ProviderError(Exception):
    pass


def explain_gemini(image_b64, lang):
    if not GEMINI_KEY:
        raise ProviderError("missing_key")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT.format(lang=LANG_NAME[lang])}]},
        "contents": [{"role": "user", "parts": [
            {"text": "Explain this picture."},
            {"inline_data": {"mime_type": "image/jpeg", "data": image_b64}},
        ]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "responseSchema": SCHEMA,
        },
    }
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_KEY},
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace")
        print(f"[gemini] HTTP {e.code}: {detail}")
        raise ProviderError("rate_limited" if e.code == 429 else "provider_error")
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"[gemini] network error: {e}")
        raise ProviderError("provider_error")
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except (KeyError, IndexError, json.JSONDecodeError):
        print(f"[gemini] unexpected response: {str(data)[:300]}")
        raise ProviderError("provider_error")


MOCK = {
    "en": {"kind": "scam_or_suspicious",
           "what": "This is a message from an unknown number pretending to be your bank.",
           "meaning": "It says your account is frozen and asks you to click a link within 24 hours. Banks do not send messages like this.",
           "action": "Do not click the link and do not reply. Call your bank using the number on the back of your card.",
           "warning": True, "warning_text": "This looks like a scam. Do not click the link.", "readable": True},
    "ms": {"kind": "scam_or_suspicious",
           "what": "Ini mesej daripada nombor yang tidak dikenali, berpura-pura menjadi bank anda.",
           "meaning": "Ia kata akaun anda dibekukan dan minta anda tekan pautan dalam 24 jam. Bank tidak hantar mesej begini.",
           "action": "Jangan tekan pautan dan jangan balas. Telefon bank anda guna nombor di belakang kad.",
           "warning": True, "warning_text": "Ini nampak seperti penipuan. Jangan tekan pautan.", "readable": True},
    "zh": {"kind": "scam_or_suspicious",
           "what": "这是一个陌生号码发来的信息，假装是你的银行。",
           "meaning": "它说你的账户被冻结，要你在24小时内点击链接。银行不会发这样的信息。",
           "action": "不要点击链接，也不要回复。请用银行卡背面的电话号码打给银行。",
           "warning": True, "warning_text": "这很可能是诈骗。不要点击链接。", "readable": True},
}


def explain_mock(image_b64, lang):
    time.sleep(1.2)  # imitate model latency so the waiting screen can be tested
    return dict(MOCK[lang])


PROVIDERS = {"gemini": explain_gemini, "mock": explain_mock}


def enforce_safety(result, lang):
    """Deterministic safety net on top of the model's answer."""
    if result.get("kind") in ("scam_or_suspicious", "payment_or_login"):
        result["warning"] = True
    if result.get("warning") and not str(result.get("warning_text", "")).strip():
        result["warning_text"] = DEFAULT_WARNING[lang]
    if not result.get("warning"):
        result["warning_text"] = ""
    for k in ("what", "meaning", "action", "warning_text"):
        result[k] = str(result.get(k, "")).strip()
    return result


def explain(image_b64, lang):
    """Provider call + safety net. Raises ProviderError."""
    result = PROVIDERS.get(PROVIDER, explain_mock)(image_b64, lang)
    return enforce_safety(result, lang)


# --------------------------------------------------------------------------
# Rate limiting (in memory). Locally this covers the whole server. On Vercel
# each warm function instance keeps its own counters, so it is a soft limit;
# the Gemini key's own quota is the hard limit there.
# --------------------------------------------------------------------------
_ip_hits = defaultdict(deque)
_day = {"date": time.strftime("%Y-%m-%d"), "count": 0}


def allow(ip):
    today = time.strftime("%Y-%m-%d")
    if _day["date"] != today:
        _day.update(date=today, count=0)
    if _day["count"] >= DAILY_CAP:
        return "daily_cap"
    q, now = _ip_hits[ip], time.time()
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= PER_IP_HOURLY:
        return "rate_limited"
    q.append(now)
    _day["count"] += 1
    return None


# --------------------------------------------------------------------------
# Request handling shared by server.py and api/explain.py
# --------------------------------------------------------------------------

def handle_explain(raw_body, ip):
    """Returns (status_code, response_dict). Never logs the image."""
    if not raw_body:
        return 400, {"error": "bad_request"}
    if len(raw_body) > MAX_BODY:
        return 413, {"error": "too_large"}
    try:
        payload = json.loads(raw_body)
        image_b64 = payload["image"]
        lang = payload.get("lang", "en")
        if lang not in LANG_NAME:
            lang = "en"
        base64.b64decode(image_b64, validate=True)
    except Exception:
        return 400, {"error": "bad_request"}

    blocked = allow(ip)
    if blocked:
        return 429, {"error": blocked}

    t0 = time.time()
    try:
        result = explain(image_b64, lang)
    except ProviderError as e:
        return 502, {"error": str(e)}
    result["ms"] = int((time.time() - t0) * 1000)
    print(f"[explain] provider={PROVIDER} lang={lang} kind={result.get('kind')} "
          f"warning={result.get('warning')} ms={result['ms']}")
    return 200, result


def client_ip(headers, fallback):
    return (headers.get("X-Forwarded-For") or fallback).split(",")[0].strip()


def write_json(handler, code, obj):
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    handler.wfile.write(raw)
