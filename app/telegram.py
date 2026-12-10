from __future__ import annotations
import os, requests

API = "https://api.telegram.org/bot{}/{}"


def _token():
    t = os.getenv("TELEGRAM_BOT_TOKEN")
    if not t:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN")
    return t


def _keyboard(buttons):
    """Accept either a flat list of buttons (one row) or a list of rows."""
    if not buttons:
        return None
    rows = buttons if isinstance(buttons[0], list) else [buttons]
    return {"inline_keyboard": rows}


def send(text, buttons=None, document_path=None):
    token = _token()
    chat = os.getenv("TELEGRAM_CHAT_ID")
    if not chat:
        raise RuntimeError("Missing TELEGRAM_CHAT_ID")
    if document_path:
        with open(document_path, "rb") as f:
            r = requests.post(API.format(token, "sendDocument"),
                              data={"chat_id": chat, "caption": text[:900]},
                              files={"document": f}, timeout=60)
        r.raise_for_status()
        return r.json()
    payload = {"chat_id": chat, "text": text[:4000], "disable_web_page_preview": True}
    kb = _keyboard(buttons)
    if kb:
        payload["reply_markup"] = kb
    r = requests.post(API.format(token, "sendMessage"), json=payload, timeout=30)
    r.raise_for_status()
    return r.json()


def updates(offset=None, timeout=0):
    params = {"timeout": timeout, "allowed_updates": '["callback_query"]'}
    if offset is not None:
        params["offset"] = offset
    r = requests.get(API.format(_token(), "getUpdates"), params=params, timeout=timeout + 15)
    r.raise_for_status()
    return r.json().get("result", [])


def answer_callback(callback_id, text="Decision received"):
    """Best effort: Telegram rejects answers to old callbacks; that must never crash the poller."""
    try:
        requests.post(API.format(_token(), "answerCallbackQuery"),
                      json={"callback_query_id": callback_id, "text": text[:200]}, timeout=15)
    except requests.RequestException as e:
        print("answer_callback failed:", type(e).__name__)
