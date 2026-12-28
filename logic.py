import json
import logging
from datetime import datetime, timedelta, timezone

import config as cfg
import db
import tg

log = logging.getLogger("shops.logic")

ADEN = timezone(timedelta(hours=3))


def now_utc():
    return datetime.now(timezone.utc)


async def save_product_photo(pid, file_id):
    data, mime = await tg.download_file(file_id)
    if not data:
        return False
    try:
        db.ex("""INSERT INTO product_photos(product_id,mime,data,updated_at) VALUES(%s,%s,%s,now())
                 ON CONFLICT (product_id) DO UPDATE SET mime=EXCLUDED.mime, data=EXCLUDED.data, updated_at=now()""",
             (pid, mime or "image/jpeg", data))
        return True
    except Exception:
        log.exception("save_product_photo failed")
        return False


def shop_public(shop):
    """Shop data for the storefront API."""
    open_ = db.shop_open(shop)
    products = []
    if open_:
        rows = db.q("""SELECT p.id, p.name, p.price, p.description, p.category, p.photo_file_id,
                              (ph.product_id IS NOT NULL) AS has_photo
                       FROM products p LEFT JOIN product_photos ph ON ph.product_id = p.id
                       WHERE p.shop_id=%s AND p.active ORDER BY p.sort, p.id""", (shop["id"],))
        for r in rows:
            photo = ""
            if r["has_photo"]:
                photo = f"/img/{r['id']}"
            elif (r["photo_file_id"] or "").startswith("static:"):
                photo = "/static/" + r["photo_file_id"][7:]
            products.append({
                "id": r["id"],
                "name": r["name"],
                "price": float(r["price"] or 0),
                "description": r["description"] or "",
                "category": r["category"] or "",
                "photo": photo,
            })
    return {
        "code": shop["code"],
        "name": shop["name"],
        "category": cfg.CATEGORIES.get(shop["category"], shop["category"]),
        "city": shop["city"] or "",
        "phone": shop["phone"] or "",
        "open": open_,
        "products": products,
    }


def create_order(shop, payload):
    """Validate and create an order. Returns (order, error)."""
    if not db.shop_open(shop):
        return None, "المتجر متوقف حالياً ولا يستقبل طلبات جديدة."
    name = (payload.get("name") or "").strip()[:80]
    phone = (payload.get("phone") or "").strip()[:30]
    address = (payload.get("address") or "").strip()[:300]
    note = (payload.get("note") or "").strip()[:300]
    items_in = payload.get("items") or []
    if len(name) < 2:
        return None, "اكتب اسمك."
    if len(phone) < 7:
        return None, "اكتب رقم جوال صحيح."
    if not items_in:
        return None, "السلة فاضية."
    ids = []
    for it in items_in:
        try:
            ids.append(int(it.get("id")))
        except Exception:
            continue
    if not ids:
        return None, "السلة فاضية."
    rows = db.q("SELECT * FROM products WHERE shop_id=%s AND active AND id = ANY(%s)", (shop["id"], ids))
    by_id = {r["id"]: r for r in rows}
    lines = []
    total = 0.0
    for it in items_in:
        try:
            pid = int(it.get("id"))
            qty = int(it.get("qty", 1))
        except Exception:
            continue
        qty = max(1, min(99, qty))
        p = by_id.get(pid)
        if not p:
            continue
        price = float(p["price"] or 0)
        line_total = round(price * qty, 2)
        total += line_total
        lines.append({"id": pid, "name": p["name"], "price": price, "qty": qty, "line_total": line_total})
    if not lines:
        return None, "المنتجات المطلوبة غير متوفرة."
    total = round(total, 2)
    code = db.new_order_code()
    logj = [{"status": "new", "at": now_utc().isoformat()}]
    order = db.ex("""INSERT INTO orders(shop_id,code,customer_name,customer_phone,address,note,total,items,status,log)
                     VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,'new',%s::jsonb) RETURNING *""",
                  (shop["id"], code, name, phone, address, note, total,
                   json.dumps(lines, ensure_ascii=False), json.dumps(logj, ensure_ascii=False)))
    return order, None


def approve_payment(payment_id, decided_by=None):
    pay = db.q1("SELECT * FROM payments WHERE id=%s", (payment_id,))
    if not pay or pay["status"] != "pending":
        return None
    shop = db.get_shop(pay["shop_id"])
    if not shop:
        return None
    settings = {k: db.setting(k, v) for k, v in cfg.DEFAULT_SETTINGS.items()}
    plan_key = pay["plan"]
    p = (settings.get("plans") or {}).get(plan_key, {})
    now = now_utc()
    base = max(now, shop["plan_expires_at"] or now)
    new_exp = base + timedelta(days=30)
    max_products = int(p.get("max_products") or 0)
    db.ex("UPDATE shops SET plan=%s, status='active', plan_expires_at=%s, max_products=%s WHERE id=%s",
          (plan_key, new_exp, max_products, shop["id"]))
    db.ex("UPDATE payments SET status='approved', decided_at=now(), decided_by=%s WHERE id=%s", (decided_by, payment_id))
    return {"shop": db.get_shop(shop["id"]), "plan": p, "expires_at": new_exp}


def reject_payment(payment_id, decided_by=None):
    pay = db.q1("SELECT * FROM payments WHERE id=%s", (payment_id,))
    if not pay or pay["status"] != "pending":
        return None
    db.ex("UPDATE payments SET status='rejected', decided_at=now(), decided_by=%s WHERE id=%s", (decided_by, payment_id))
    return db.get_shop(pay["shop_id"])


async def expire_and_remind():
    """Daily cron: expire ended shops, remind those ending in 2 days. Returns summary counts."""
    now = now_utc()
    out = {"expired": 0, "reminded": 0}
    rows = db.q("SELECT * FROM shops WHERE status IN ('trial','active')")
    for s in rows:
        end = s["trial_ends_at"] if s["status"] == "trial" else s["plan_expires_at"]
        if not end:
            continue
        if end <= now:
            db.ex("UPDATE shops SET status='expired' WHERE id=%s", (s["id"],))
            out["expired"] += 1
            if s["owner_tg"]:
                await tg.send_message(s["owner_tg"],
                                      f"⌛ انتهى اشتراك متجر <b>{tg.esc(s['name'])}</b>.\nمتجرك متوقف الآن عن استقبال الطلبات.\nجدّد من «💳 الاشتراك» ليعود شغّالاً.",
                                      tg.kb([[tg.btn("💳 تجديد الاشتراك", callback_data="sub")]]))
        elif end - now <= timedelta(days=2):
            meta = s["meta"] or {}
            last = meta.get("remind_date")
            today = now.astimezone(ADEN).strftime("%Y-%m-%d")
            if last != today and s["owner_tg"]:
                meta["remind_date"] = today
                db.ex("UPDATE shops SET meta=%s::jsonb WHERE id=%s", (json.dumps(meta, ensure_ascii=False), s["id"]))
                out["reminded"] += 1
                days = max(0, (end - now).days)
                await tg.send_message(s["owner_tg"],
                                      f"⏰ تذكير: اشتراك متجر <b>{tg.esc(s['name'])}</b> ينتهي بعد {days} يوم.\nجدّد من «💳 الاشتراك» عشان ما يتوقف متجرك.",
                                      tg.kb([[tg.btn("💳 تجديد الاشتراك", callback_data="sub")]]))
    return out
