"""بوت المتاجر اليمنية — FastAPI + webhook تلغرام + المتجر الإلكتروني + لوحة المشرف."""
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

import api
import bot
import config as cfg
import db
import logic
import tg

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("shops.app")

ADEN = timezone(timedelta(hours=3))

COMMANDS = [
    ("start", "لوحة متجرك / المتجر"),
    ("menu", "القائمة الرئيسية"),
    ("help", "المساعدة"),
    ("id", "معرّف حسابك"),
]

_poll_task = None
_cron_task = None
_last_cron_date = None


async def polling_loop():
    offset = 0
    await tg.delete_webhook()
    while True:
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.get(f"{tg.API}/getUpdates", params={"offset": offset, "timeout": 25})
                j = r.json()
            for upd in j.get("result") or []:
                offset = max(offset, int(upd.get("update_id", 0)) + 1)
                asyncio.create_task(bot.handle_update(upd))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("polling error: %s", e)
            await asyncio.sleep(3)


async def cron_loop():
    global _last_cron_date
    while True:
        try:
            now = datetime.now(ADEN)
            today = now.strftime("%Y-%m-%d")
            if now.hour >= 9 and _last_cron_date != today:
                _last_cron_date = today
                out = await logic.expire_and_remind()
                log.info("daily cron: %s", out)
                if now.weekday() == 5:
                    try:
                        wr = await bot.send_weekly_reports()
                        log.info("weekly reports: %s", wr)
                    except Exception:
                        log.exception("weekly reports failed")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("cron loop failed")
        await asyncio.sleep(600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _poll_task, _cron_task
    try:
        db.init()
    except Exception:
        log.exception("db.init failed")
    try:
        if cfg.TG_DRY or not cfg.BOT_TOKEN:
            log.info("TG_DRY mode / no BOT_TOKEN; skipping Telegram setup")
        else:
            me = await tg.get_me()
            uname = ((me or {}).get("result") or {}).get("username")
            if uname and not cfg.BOT_USERNAME:
                cfg.BOT_USERNAME = uname
                log.info("bot username: %s", uname)
            await tg.set_commands(COMMANDS)
            if cfg.MODE == "webhook" and cfg.WEBHOOK_BASE:
                r = await tg.set_webhook(f"{cfg.WEBHOOK_BASE}/telegram/webhook", cfg.WEBHOOK_SECRET)
                log.info("setWebhook: %s", str(r)[:200])
            else:
                _poll_task = asyncio.create_task(polling_loop())
                log.info("polling started")
    except Exception:
        log.exception("telegram setup failed")
    _cron_task = asyncio.create_task(cron_loop())
    yield
    for t in (_poll_task, _cron_task):
        if t:
            t.cancel()


app = FastAPI(title="بوت المتاجر اليمنية", lifespan=lifespan)
app.include_router(api.router)

static_dir = cfg.BASE_DIR / "static"
try:
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
except Exception as e:
    log.warning("static mount failed: %s", e)


@app.get("/")
async def root():
    if (static_dir / "landing.html").exists():
        return FileResponse(str(static_dir / "landing.html"))
    return RedirectResponse("/admin")


@app.get("/s/{code}")
async def storefront(code: str):
    if not (static_dir / "store.html").exists():
        return HTMLResponse("<h1>المتجر</h1>")
    return FileResponse(str(static_dir / "store.html"))


@app.get("/admin")
async def admin_page():
    if not (static_dir / "admin.html").exists():
        return HTMLResponse("<h1>لوحة المشرف</h1>")
    return FileResponse(str(static_dir / "admin.html"))


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    if cfg.WEBHOOK_SECRET:
        got = request.headers.get("x-telegram-bot-api-secret-token", "")
        if got != cfg.WEBHOOK_SECRET:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    try:
        upd = await request.json()
    except Exception:
        return JSONResponse({"ok": False}, status_code=400)
    asyncio.create_task(bot.handle_update(upd))
    return {"ok": True}
