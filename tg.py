import json
import logging

import httpx

import config as cfg

log = logging.getLogger("shops.tg")
API = f"https://api.telegram.org/bot{cfg.BOT_TOKEN}"


def esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


async def api(method, data=None, files=None, timeout=60):
    data = data or {}
    if cfg.TG_DRY or not cfg.BOT_TOKEN:
        print("TG_DRY", method, str(data)[:500], "files" if files else "")
        if method in ("sendMessage", "editMessageText"):
            return {"ok": True, "result": {"message_id": 1, "chat": {"id": data.get("chat_id", 0)}}}
        if method == "getMe":
            return {"ok": True, "result": {"id": 1, "username": cfg.BOT_USERNAME or "shops_test_bot"}}
        return {"ok": True, "result": {}}
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            if files:
                r = await c.post(f"{API}/{method}", data=data, files=files)
            else:
                r = await c.post(f"{API}/{method}", json=data)
            j = r.json()
            if not j.get("ok"):
                log.warning("TG %s failed: %s", method, str(j)[:400])
            return j
    except Exception as e:
        log.exception("TG %s error", method)
        return {"ok": False, "description": str(e)}


def _mk(markup):
    if not markup:
        return None
    if isinstance(markup, str):
        return markup
    return json.dumps(markup, ensure_ascii=False)


def btn(text, **kwargs):
    return {"text": text, **kwargs}


def kb(rows):
    return {"inline_keyboard": rows}


async def send_message(chat_id, text, reply_markup=None, parse_mode="HTML", preview=False):
    data = {"chat_id": chat_id, "text": (text or "")[:4096], "parse_mode": parse_mode,
            "disable_web_page_preview": not preview}
    m = _mk(reply_markup)
    if m:
        data["reply_markup"] = m
    return await api("sendMessage", data)


async def edit_message(chat_id, message_id, text, reply_markup=None, parse_mode="HTML"):
    data = {"chat_id": chat_id, "message_id": message_id, "text": (text or "")[:4096], "parse_mode": parse_mode,
            "disable_web_page_preview": True}
    m = _mk(reply_markup)
    if m:
        data["reply_markup"] = m
    return await api("editMessageText", data)


async def delete_message(chat_id, message_id):
    return await api("deleteMessage", {"chat_id": chat_id, "message_id": message_id})


async def answer_cb(cb_id, text="", alert=False):
    return await api("answerCallbackQuery", {"callback_query_id": cb_id, "text": text[:200], "show_alert": alert})


async def send_photo(chat_id, photo, caption="", reply_markup=None, mime=None):
    data = {"chat_id": chat_id, "caption": caption[:1024], "parse_mode": "HTML"}
    m = _mk(reply_markup)
    if m:
        data["reply_markup"] = m
    if isinstance(photo, (bytes, bytearray)):
        mime = mime or "image/jpeg"
        ext = "png" if "png" in mime else ("webp" if "webp" in mime else "jpg")
        return await api("sendPhoto", data, files={"photo": (f"photo.{ext}", bytes(photo), mime)}, timeout=120)
    data["photo"] = photo
    return await api("sendPhoto", data)


async def get_me():
    return await api("getMe")


async def set_webhook(url, secret):
    return await api("setWebhook", {"url": url, "secret_token": secret,
                                    "allowed_updates": ["message", "callback_query"]})


async def delete_webhook():
    return await api("deleteWebhook", {"drop_pending_updates": False})


async def set_commands(cmds):
    return await api("setCommands" and "setMyCommands", {"commands": [{"command": c, "description": d} for c, d in cmds]})


async def download_file(file_id):
    """Download a Telegram file by id. Returns (bytes, mime) or (None, None)."""
    if cfg.TG_DRY or not cfg.BOT_TOKEN:
        return None, None
    try:
        r = await api("getFile", {"file_id": file_id})
        path = ((r or {}).get("result") or {}).get("file_path")
        if not path:
            return None, None
        async with httpx.AsyncClient(timeout=60) as c:
            resp = await c.get(f"https://api.telegram.org/file/bot{cfg.BOT_TOKEN}/{path}")
            if resp.status_code != 200:
                return None, None
            mime = "image/jpeg"
            if path.lower().endswith(".png"):
                mime = "image/png"
            return resp.content, mime
    except Exception:
        log.exception("download_file failed")
        return None, None
