import asyncio
import hashlib
import io
import logging
from datetime import datetime, timedelta, timezone

import qrcode
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

import ai
import bot
import config as cfg
import db
import logic
import tg

log = logging.getLogger("shops.api")
router = APIRouter()


def admin_token():
    return hashlib.sha256((cfg.SECRET_KEY + ":admin").encode()).hexdigest()


def _settings():
    return {k: db.setting(k, v) for k, v in cfg.DEFAULT_SETTINGS.items()}


def _plan_maxp(plans, plan_key):
    p = (plans or {}).get(plan_key) or {}
    try:
        return int(p.get("max_products") or 0)
    except Exception:
        return 0


def check_admin(request: Request, token=None):
    t = token or request.headers.get("x-admin-token") or request.query_params.get("token")
    return bool(t) and t == admin_token()


@router.get("/health")
async def health():
    ok = True
    try:
        db.q1("SELECT 1 AS x")
    except Exception:
        ok = False
    return {"ok": ok, "service": "shops-bot", "db": ok, "time": datetime.now(timezone.utc).isoformat()}


@router.get("/api/shop/{code}")
async def api_shop(code: str):
    shop = db.get_shop_by_code(code)
    if not shop:
        return JSONResponse({"error": "المتجر غير موجود"}, status_code=404)
    if db.shop_open(shop):
        logic.track_visit(shop["id"])
    return {"shop": logic.shop_public(shop)}


@router.post("/api/shop/{code}/order")
async def api_order(code: str, request: Request):
    shop = db.get_shop_by_code(code)
    if not shop:
        return JSONResponse({"error": "المتجر غير موجود"}, status_code=404)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "بيانات غير صحيحة"}, status_code=400)
    order, err = logic.create_order(shop, payload or {})
    if err:
        return JSONResponse({"error": err}, status_code=400)
    try:
        await bot.notify_owner_new_order(shop, order)
    except Exception:
        log.exception("notify owner failed")
    return {"ok": True, "code": order["code"], "total": float(order["total"]), "status": order["status"]}


@router.post("/api/shop/{code}/coupon")
async def api_coupon(code: str, request: Request):
    shop = db.get_shop_by_code(code)
    if not shop or not db.shop_open(shop):
        return JSONResponse({"error": "المتجر غير متاح حالياً"}, status_code=404)
    try:
        body = await request.json()
    except Exception:
        body = {}
    cop_code = str((body or {}).get("coupon") or "").strip()[:32]
    subtotal = 0.0
    for it in (body or {}).get("items") or []:
        try:
            pid, qty = int(it.get("id")), max(1, min(99, int(it.get("qty", 1))))
        except Exception:
            continue
        p = db.q1("SELECT price FROM products WHERE id=%s AND shop_id=%s AND active", (pid, shop["id"]))
        if p:
            subtotal += float(p["price"] or 0) * qty
    cop, discount, err = logic.coupon_check(shop, cop_code, subtotal)
    if err:
        return JSONResponse({"error": err}, status_code=400)
    return {"ok": True, "code": cop["code"], "label": logic.coupon_label(cop), "discount": discount}


@router.post("/api/order/{code}/rate")
async def api_rate(code: str, request: Request):
    o = db.q1("SELECT * FROM orders WHERE code=%s", (code.upper(),)) or db.q1("SELECT * FROM orders WHERE code=%s", (code,))
    if not o:
        return JSONResponse({"error": "الطلب غير موجود"}, status_code=404)
    if o["status"] != "delivered":
        return JSONResponse({"error": "التقييم يتاح بعد تسليم الطلب."}, status_code=400)
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        stars = int((body or {}).get("stars") or 0)
    except Exception:
        stars = 0
    if stars < 1 or stars > 5:
        return JSONResponse({"error": "اختر من 1 إلى 5 نجوم."}, status_code=400)
    comment = str((body or {}).get("comment") or "").strip()[:300]
    db.ex("""INSERT INTO ratings(shop_id, order_id, stars, comment) VALUES(%s,%s,%s,%s)
             ON CONFLICT (order_id) DO UPDATE SET stars=EXCLUDED.stars, comment=EXCLUDED.comment""",
          (o["shop_id"], o["id"], stars, comment))
    r = logic.shop_rating(o["shop_id"])
    return {"ok": True, "avg": r["avg"], "count": r["count"]}


@router.get("/api/order/{code}")
async def api_track(code: str):
    o = db.q1("SELECT * FROM orders WHERE code=%s", (code.upper(),))
    if not o:
        o = db.q1("SELECT * FROM orders WHERE code=%s", (code,))
    if not o:
        return JSONResponse({"error": "الطلب غير موجود"}, status_code=404)
    shop = db.get_shop(o["shop_id"])
    rated = db.q1("SELECT stars, comment FROM ratings WHERE order_id=%s", (o["id"],))
    return {"order": {
        "code": o["code"],
        "status": o["status"],
        "status_label": cfg.ORDER_STATUS.get(o["status"], o["status"]),
        "total": float(o["total"] or 0),
        "discount": float(o.get("discount") or 0),
        "coupon": o.get("coupon_code") or "",
        "items": o["items"] or [],
        "created_at": o["created_at"].isoformat() if o["created_at"] else None,
        "shop_name": shop["name"] if shop else "",
        "shop_code": shop["code"] if shop else "",
        "shop_phone": shop["phone"] if shop else "",
        "rating": {"stars": rated["stars"], "comment": rated["comment"]} if rated else None,
    }}


@router.get("/img/{pid}")
async def img(pid: int):
    row = db.q1("SELECT mime, data FROM product_photos WHERE product_id=%s", (pid,))
    if not row:
        return Response(status_code=404)
    return Response(content=bytes(row["data"]), media_type=row["mime"] or "image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get("/logo/{code}")
async def logo(code: str):
    shop = db.get_shop_by_code(code)
    if not shop:
        return Response(status_code=404)
    row = db.q1("SELECT mime, data FROM shop_logos WHERE shop_id=%s", (shop["id"],))
    if not row:
        return Response(status_code=404)
    return Response(content=bytes(row["data"]), media_type=row["mime"] or "image/jpeg",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/qr/{code}.png")
async def qr_png(code: str):
    shop = db.get_shop_by_code(code)
    if not shop:
        return Response(status_code=404)
    link = bot.public_link(shop)
    qr = qrcode.QRCode(box_size=10, border=2)
    qr.add_data(link)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#12243b", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.post("/api/shop/{code}/ask")
async def api_ask(code: str, request: Request):
    shop = db.get_shop_by_code(code)
    if not shop or not db.shop_open(shop):
        return JSONResponse({"error": "المتجر غير متاح حالياً"}, status_code=404)
    if not ai.available():
        return {"answer": "مساعد المتجر غير متاح حالياً، تواصل مع المحل مباشرة."}
    try:
        body = await request.json()
    except Exception:
        body = {}
    q = str((body or {}).get("q") or "").strip()[:300]
    if len(q) < 2:
        return JSONResponse({"error": "اكتب سؤالك"}, status_code=400)
    prods = [{"name": p["name"], "price": float(p["price"] or 0), "description": p["description"] or ""}
             for p in db.q("SELECT name, price, description FROM products WHERE shop_id=%s AND active ORDER BY sort, id", (shop["id"],))]
    ans = await ai.answer_customer(shop, prods, q)
    return {"answer": ans or "ما قدرت أجاوب الحين، جرب مرة ثانية."}


@router.get("/cron")
async def cron(request: Request, key: str = ""):
    if key != cfg.CRON_KEY:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    out = await logic.expire_and_remind()
    return {"ok": True, **out}


# ---------------- admin web API ----------------

@router.post("/api/admin/login")
async def admin_login(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    pw = (body or {}).get("password") or ""
    if pw != cfg.ADMIN_PASSWORD:
        return JSONResponse({"error": "كلمة المرور غير صحيحة"}, status_code=401)
    return {"token": admin_token()}


@router.get("/api/admin/overview")
async def admin_overview(request: Request):
    if not check_admin(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    shops = db.q("SELECT * FROM shops ORDER BY id DESC")
    now = datetime.now(timezone.utc)
    aden_today = now.astimezone(bot.ADEN).date()
    day_start = datetime(aden_today.year, aden_today.month, aden_today.day, tzinfo=bot.ADEN)
    soon_limit = now + timedelta(days=3)
    try:
        tday = db.q1("SELECT COUNT(*) AS c, COALESCE(SUM(total),0) AS s FROM orders WHERE created_at >= %s", (day_start,))
        vday = db.q1("SELECT COALESCE(SUM(count),0) AS c FROM shop_visits WHERE day=%s", (aden_today,))
        vmap = {r["shop_id"]: r for r in db.q("SELECT shop_id, COALESCE(SUM(count),0) AS total, COALESCE(SUM(CASE WHEN day=%s THEN count ELSE 0 END),0) AS today FROM shop_visits GROUP BY shop_id", (aden_today,))}
        rmap = {r["shop_id"]: r for r in db.q("SELECT shop_id, COUNT(*) AS c, AVG(stars)::float AS a FROM ratings GROUP BY shop_id")}
    except Exception:
        log.exception("admin overview stats failed")
        tday, vday, vmap, rmap = {"c": 0, "s": 0}, {"c": 0}, {}, {}
    out = []
    totals = {"shops": len(shops), "active": 0, "trial": 0, "expired": 0, "orders": 0,
              "orders_new": 0, "ending_soon": 0, "pending_payments": 0,
              "orders_today": int(tday["c"] or 0), "orders_today_value": float(tday["s"] or 0),
              "visits_today": int(vday["c"] or 0)}
    for s in shops:
        pc = db.q1("SELECT COUNT(*) AS c FROM products WHERE shop_id=%s", (s["id"],))["c"]
        oc = db.q1("SELECT COUNT(*) AS c FROM orders WHERE shop_id=%s", (s["id"],))["c"]
        on = db.q1("SELECT COUNT(*) AS c FROM orders WHERE shop_id=%s AND status='new'", (s["id"],))["c"]
        if s["status"] == "active":
            totals["active"] += 1
        if s["status"] == "trial":
            totals["trial"] += 1
        if s["status"] == "expired":
            totals["expired"] += 1
        totals["orders"] += oc
        totals["orders_new"] += on
        ending_soon = bool(s["status"] == "trial" and s["trial_ends_at"] and now < s["trial_ends_at"] <= soon_limit)
        if ending_soon:
            totals["ending_soon"] += 1
        vr = vmap.get(s["id"]) or {}
        rr = rmap.get(s["id"]) or {}
        out.append({
            "id": s["id"], "code": s["code"], "name": s["name"],
            "category": cfg.CATEGORIES.get(s["category"], s["category"]),
            "city": s["city"], "phone": s["phone"], "owner_tg": s["owner_tg"], "owner_name": s["owner_name"],
            "status": s["status"], "plan": s["plan"], "max_products": int(s.get("max_products") or 0),
            "trial_ends_at": s["trial_ends_at"].isoformat() if s["trial_ends_at"] else None,
            "plan_expires_at": s["plan_expires_at"].isoformat() if s["plan_expires_at"] else None,
            "products": pc, "orders": oc, "orders_new": on,
            "created_at": s["created_at"].isoformat() if s["created_at"] else None,
            "open": db.shop_open(s),
            "points": int(s.get("points") or 0),
            "referred_by": s.get("referred_by"),
            "ending_soon": ending_soon,
            "visits_total": int(vr.get("total") or 0),
            "visits_today": int(vr.get("today") or 0),
            "rating_avg": round(float(rr.get("a") or 0), 1),
            "rating_count": int(rr.get("c") or 0),
        })
    pays = db.q("""SELECT p.*, s.name AS shop_name, s.code AS shop_code, s.owner_tg
                   FROM payments p LEFT JOIN shops s ON s.id=p.shop_id
                   ORDER BY (p.status='pending') DESC, p.id DESC LIMIT 50""")
    payments = [{
        "id": p["id"], "shop_id": p["shop_id"], "shop_name": p["shop_name"], "shop_code": p["shop_code"],
        "plan": p["plan"], "amount": float(p["amount"] or 0), "ref": p["ref"], "status": p["status"],
        "created_at": p["created_at"].isoformat() if p["created_at"] else None,
    } for p in pays]
    totals["pending_payments"] = sum(1 for p in payments if p["status"] == "pending")
    try:
        totals["customers"] = int(db.q1("SELECT COUNT(DISTINCT customer_tg) AS c FROM orders WHERE customer_tg IS NOT NULL")["c"] or 0)
    except Exception:
        totals["customers"] = 0
    rr = db.q1("SELECT COUNT(*) AS c, COALESCE(SUM(bonus),0) AS s FROM referrals")
    totals["referrals"] = rr["c"]
    totals["points_awarded"] = int(rr["s"] or 0)
    return {"stats": totals, "shops": out, "payments": payments}


@router.post("/api/admin/payment")
async def admin_payment(request: Request):
    if not check_admin(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    pid = int((body or {}).get("id") or 0)
    action = (body or {}).get("action")
    pay = db.q1("SELECT * FROM payments WHERE id=%s", (pid,))
    if not pay:
        return JSONResponse({"error": "not found"}, status_code=404)
    if action == "approve":
        res = logic.approve_payment(pid)
        if not res:
            return JSONResponse({"error": "already decided"}, status_code=400)
        s = res["shop"]
        if s and s["owner_tg"]:
            await tg.send_message(s["owner_tg"],
                                  f"🎉 تم تفعيل اشتراك <b>{tg.esc(res['plan'].get('name', pay['plan']))}</b> لمتجر <b>{tg.esc(s['name'])}</b> لمدة 30 يوماً.\nمتجرك شغّال الآن ✅")
        return {"ok": True}
    if action == "reject":
        s = logic.reject_payment(pid)
        if not s:
            return JSONResponse({"error": "already decided"}, status_code=400)
        if s["owner_tg"]:
            await tg.send_message(s["owner_tg"], "لم نتمكن من التحقق من التحويل. تأكد من رقم العملية أو تواصل معنا.")
        return {"ok": True}
    return JSONResponse({"error": "bad action"}, status_code=400)


@router.post("/api/admin/shop")
async def admin_shop(request: Request):
    if not check_admin(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    sid = int((body or {}).get("id") or 0)
    action = (body or {}).get("action")
    shop = db.get_shop(sid)
    if not shop:
        return JSONResponse({"error": "not found"}, status_code=404)
    if action == "pause":
        db.ex("UPDATE shops SET status='paused' WHERE id=%s", (sid,))
    elif action == "open":
        now = datetime.now(timezone.utc)
        if shop["status"] == "paused":
            if shop["plan"] == "active" and shop["plan_expires_at"] and shop["plan_expires_at"] > now:
                new_st = "active"
            elif shop["trial_ends_at"] and shop["trial_ends_at"] > now:
                new_st = "trial"
            else:
                new_st = "expired"
            db.ex("UPDATE shops SET status=%s WHERE id=%s", (new_st, sid))
    elif action == "extend30":
        now = datetime.now(timezone.utc)
        base = max(now, shop["plan_expires_at"] or now)
        plans = _settings().get("plans") or {}
        plan = "basic" if shop["plan"] == "trial" else shop["plan"]
        db.ex("UPDATE shops SET plan=%s, status='active', plan_expires_at=%s, max_products=%s WHERE id=%s",
              (plan, base + timedelta(days=30), _plan_maxp(plans, plan), sid))
    elif action == "activate":
        now = datetime.now(timezone.utc)
        plans = _settings().get("plans") or {}
        plan = "basic" if shop["plan"] == "trial" else shop["plan"]
        if plan not in plans:
            plan = next(iter(plans.keys()), "basic")
        exp = shop["plan_expires_at"] if (shop["plan_expires_at"] and shop["plan_expires_at"] > now) else now + timedelta(days=30)
        db.ex("UPDATE shops SET plan=%s, status='active', plan_expires_at=%s, max_products=%s WHERE id=%s",
              (plan, exp, _plan_maxp(plans, plan), sid))
    elif action == "setplan":
        plan = str((body or {}).get("plan") or "")
        plans = _settings().get("plans") or {}
        if plan not in plans:
            return JSONResponse({"error": "الخطة غير موجودة"}, status_code=400)
        db.ex("UPDATE shops SET plan=%s, max_products=%s WHERE id=%s", (plan, _plan_maxp(plans, plan), sid))
    elif action == "remind":
        if not shop.get("owner_tg"):
            return JSONResponse({"error": "صاحب المتجر ما عنده حساب تلغرام مسجّل"}, status_code=400)
        name = shop["name"] or "متجرك"
        if shop["status"] == "trial" and shop["trial_ends_at"]:
            d = shop["trial_ends_at"].astimezone(bot.ADEN)
            when = d.strftime("%Y-%m-%d")
            text = (f"⏳ تجربة <b>{tg.esc(name)}</b> في بوت المتاجر اليمنية راح تنتهي في {when}.\n"
                    "جدّد اشتراكك من زر «💳 الاشتراك» في لوحة متجرك عشان متجرك يكمل ويستقبل طلبات.")
        elif shop["status"] == "expired" or not db.shop_open(shop):
            text = (f"⚠️ <b>{tg.esc(name)}</b>: اشتراك متجرك منتهي أو متوقف حالياً.\n"
                    "جدّده من زر «💳 الاشتراك» في لوحة متجرك عشان يرجع يظهر للعملاء.")
        else:
            text = (f"📣 <b>{tg.esc(name)}</b>: متجرك شغال ✅\n"
                    "نذكّرك تراجع منتجاتك وأسعارها، وتنشر رابط متجرك لعملائك.")
        r = await tg.send_message(int(shop["owner_tg"]), text)
        if not (r or {}).get("ok"):
            return JSONResponse({"error": "تعذّر إرسال الرسالة للبوت، جرّب ثاني"}, status_code=502)
        return {"ok": True, "sent": True}
    else:
        return JSONResponse({"error": "bad action"}, status_code=400)
    return {"ok": True}


# ---------------- admin settings / broadcast / orders ----------------

import re as _re

_SETTING_LIMITS = (("trial_days", 0, 365), ("trial_max_products", 0, 100000))


def _clean_settings(body):
    out = {}
    if not isinstance(body, dict):
        raise ValueError("بيانات غير صحيحة")
    if "plans" in body:
        plans = body.get("plans")
        if not isinstance(plans, dict):
            raise ValueError("الخطط غير صحيحة")
        clean = {}
        for k, v in plans.items():
            key = str(k or "").strip().lower()
            if not _re.match(r"^[a-z0-9_-]{1,20}$", key):
                raise ValueError("مفتاح الخطة لازم حروف إنجليزية صغيرة وأرقام و - أو _ فقط (حتى 20 حرف)")
            if key in clean:
                raise ValueError("مفتاح الخطة مكرر: " + key)
            if not isinstance(v, dict):
                continue
            name = str(v.get("name") or "").strip()[:40]
            if not name:
                raise ValueError("اسم الخطة مطلوب")
            try:
                price = int(float(v.get("price_yer") or 0))
                maxp = int(float(v.get("max_products") or 0))
            except Exception:
                raise ValueError("سعر أو حد المنتجات غير صحيح في الخطة " + name)
            if price < 0 or maxp < 0:
                raise ValueError("السعر والحد لا يكونون سالبين")
            clean[key] = {"name": name, "price_yer": price, "max_products": maxp}
        if not clean:
            raise ValueError("لازم تبقى خطة واحدة على الأقل")
        out["plans"] = clean
    for k, lo, hi in _SETTING_LIMITS:
        if k in body:
            try:
                val = int(float(body.get(k) or 0))
            except Exception:
                raise ValueError("قيمة غير صحيحة: " + k)
            out[k] = max(lo, min(hi, val))
    for k, lim in (("wallet_number", 60), ("wallet_name", 80), ("brand", 120)):
        if k in body:
            out[k] = str(body.get(k) or "").strip()[:lim]
    return out


@router.get("/api/admin/settings")
async def admin_get_settings(request: Request):
    if not check_admin(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return {"settings": _settings()}


@router.post("/api/admin/settings")
async def admin_set_settings(request: Request):
    if not check_admin(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "بيانات غير صحيحة"}, status_code=400)
    try:
        clean = _clean_settings(body or {})
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    for k, v in clean.items():
        db.set_setting(k, v)
    return {"ok": True, "settings": _settings()}


@router.get("/api/admin/orders")
async def admin_orders(request: Request, limit: int = 50):
    if not check_admin(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        limit = max(1, min(200, int(limit or 50)))
    except Exception:
        limit = 50
    rows = db.q("""SELECT o.id, o.code, o.shop_id, o.customer_name, o.customer_phone, o.address, o.total,
                          o.items, o.status, o.created_at, s.name AS shop_name, s.code AS shop_code
                   FROM orders o LEFT JOIN shops s ON s.id=o.shop_id
                   ORDER BY o.id DESC LIMIT %s""", (limit,))
    out = []
    for o in rows:
        items = o.get("items") or []
        try:
            cnt = len(items) if isinstance(items, list) else 0
        except Exception:
            cnt = 0
        out.append({
            "id": o["id"], "code": o["code"], "shop_id": o["shop_id"], "shop_name": o["shop_name"], "shop_code": o["shop_code"],
            "customer_name": o["customer_name"], "customer_phone": o["customer_phone"], "address": o["address"],
            "total": float(o["total"] or 0), "items_count": cnt, "status": o["status"],
            "status_label": cfg.ORDER_STATUS.get(o["status"], o["status"]),
            "created_at": o["created_at"].isoformat() if o["created_at"] else None,
        })
    return {"orders": out, "count": len(out)}


@router.post("/api/admin/broadcast")
async def admin_broadcast(request: Request):
    if not check_admin(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "بيانات غير صحيحة"}, status_code=400)
    body = body or {}
    target = str(body.get("target") or "")
    raw_text = str(body.get("text") or "").strip()
    if not raw_text:
        return JSONResponse({"error": "نص الرسالة فارغ"}, status_code=400)
    if len(raw_text) > 3500:
        return JSONResponse({"error": "الرسالة طويلة (الحد 3500 حرف)"}, status_code=400)
    copy_me = bool(body.get("copy_me"))
    now = datetime.now(timezone.utc)
    soon_limit = now + timedelta(days=3)
    shops = db.q("SELECT * FROM shops ORDER BY id")
    recips = []  # (chat_id, shop or None)
    if target in ("owners", "owners_open", "owners_trial", "owners_ending"):
        seen = set()
        for s in shops:
            if not s.get("owner_tg") or int(s["owner_tg"]) in seen:
                continue
            ok = False
            if target == "owners":
                ok = True
            elif target == "owners_open":
                ok = db.shop_open(s)
            elif target == "owners_trial":
                ok = s["status"] == "trial"
            elif target == "owners_ending":
                ok = (s["status"] == "expired"
                      or (s["trial_ends_at"] and now < s["trial_ends_at"] <= soon_limit)
                      or (s["plan_expires_at"] and now < s["plan_expires_at"] <= soon_limit))
            if ok:
                seen.add(int(s["owner_tg"]))
                recips.append((int(s["owner_tg"]), s))
    elif target == "customers":
        rows = db.q("SELECT DISTINCT customer_tg FROM orders WHERE customer_tg IS NOT NULL")
        for r in rows:
            try:
                recips.append((int(r["customer_tg"]), None))
            except Exception:
                pass
    elif target == "shop":
        try:
            sid = int(body.get("shop_id") or 0)
        except Exception:
            sid = 0
        s = next((x for x in shops if int(x["id"]) == sid), None)
        if not s:
            return JSONResponse({"error": "المتجر غير موجود"}, status_code=404)
        if not s.get("owner_tg"):
            return JSONResponse({"error": "صاحب المتجر ما عنده حساب تلغرام مسجّل"}, status_code=400)
        recips.append((int(s["owner_tg"]), s))
    else:
        return JSONResponse({"error": "الفئة غير معروفة"}, status_code=400)
    if not recips:
        return JSONResponse({"error": "ما في مستلمين لهذه الفئة حالياً"}, status_code=400)

    safe_text = tg.esc(raw_text)

    def render(shop):
        t = safe_text
        if shop is not None:
            t = t.replace("{shop}", tg.esc(shop["name"] or "")).replace("{owner}", tg.esc(shop.get("owner_name") or ""))
        else:
            t = t.replace("{shop}", "").replace("{owner}", "")
        return t

    sent = 0
    failed = 0
    for chat_id, shop in recips:
        try:
            r = await tg.send_message(chat_id, render(shop))
            if (r or {}).get("ok"):
                sent += 1
            else:
                failed += 1
        except Exception:
            failed += 1
            log.exception("broadcast send failed")
        await asyncio.sleep(0.05)
    copy_ok = False
    if copy_me and cfg.ADMIN_TG:
        try:
            head = "📋 نسخة من رسالة الإذاعة — المستلمون: " + str(len(recips)) + " — أُرسل: " + str(sent) + " — فشل: " + str(failed)
            r = await tg.send_message(cfg.ADMIN_TG, head + "\n\n" + render(None))
            copy_ok = bool((r or {}).get("ok"))
        except Exception:
            copy_ok = False
    return {"ok": True, "targets": len(recips), "sent": sent, "failed": failed, "copy_me": copy_ok}

