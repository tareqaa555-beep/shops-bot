import json
import logging
import re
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


HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def valid_hex(v):
    return bool(isinstance(v, str) and HEX_RE.match(v.strip()))


def hex_lum(v):
    """Relative luminance 0..1 for contrast checks."""
    h = v.strip().lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    def f(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


async def save_shop_logo(shop_id, file_id):
    data, mime = await tg.download_file(file_id)
    if not data or len(data) > 5 * 1024 * 1024:
        return False
    try:
        db.ex("""INSERT INTO shop_logos(shop_id,mime,data,updated_at) VALUES(%s,%s,%s,now())
                 ON CONFLICT (shop_id) DO UPDATE SET mime=EXCLUDED.mime, data=EXCLUDED.data, updated_at=now()""",
              (shop_id, mime or "image/jpeg", data))
        shop = db.get_shop(shop_id)
        meta = dict((shop or {}).get("meta") or {})
        meta["logo_ts"] = int(now_utc().timestamp())
        db.ex("UPDATE shops SET meta=%s::jsonb WHERE id=%s", (json.dumps(meta, ensure_ascii=False), shop_id))
        return True
    except Exception:
        log.exception("save_shop_logo failed")
        return False


def delete_shop_logo(shop_id):
    db.ex("DELETE FROM shop_logos WHERE shop_id=%s", (shop_id,))
    shop = db.get_shop(shop_id)
    meta = dict((shop or {}).get("meta") or {})
    meta.pop("logo_ts", None)
    db.ex("UPDATE shops SET meta=%s::jsonb WHERE id=%s", (json.dumps(meta, ensure_ascii=False), shop_id))


def shop_prefs(shop):
    """Customization preferences for a shop, with defaults filled in."""
    meta = shop.get("meta") or {}
    theme_key = meta.get("theme") if meta.get("theme") in cfg.THEMES else "royal"
    th = dict(cfg.THEMES[theme_key])
    th["key"] = theme_key
    if valid_hex(meta.get("primary")):
        th["primary"] = meta["primary"].strip().lower()
    if valid_hex(meta.get("accent")):
        th["accent"] = meta["accent"].strip().lower()
    has_logo = bool(db.q1("SELECT 1 AS x FROM shop_logos WHERE shop_id=%s", (shop["id"],)))
    return {
        "tagline": meta.get("tagline") or "",
        "announcement": meta.get("announcement") or "",
        "theme": th,
        "custom_primary": valid_hex(meta.get("primary")),
        "custom_accent": valid_hex(meta.get("accent")),
        "show_search": meta.get("show_search", True) is not False,
        "show_categories": meta.get("show_categories", True) is not False,
        "show_call": meta.get("show_call", True) is not False,
        "whatsapp": meta.get("whatsapp") or "",
        "delivery_fee": float(meta.get("delivery_fee") or 0),
        "min_order": float(meta.get("min_order") or 0),
        "pay_note": meta.get("pay_note") or "",
        "hours": meta.get("hours") or "",
        "logo": (f"/logo/{shop['code']}?v={int(meta.get('logo_ts') or 0)}" if has_logo else ""),
    }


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
    data = {
        "code": shop["code"],
        "name": shop["name"],
        "category": cfg.CATEGORIES.get(shop["category"], shop["category"]),
        "city": shop["city"] or "",
        "phone": shop["phone"] or "",
        "open": open_,
        "products": products,
    }
    data.update(shop_prefs(shop))
    return data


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
    meta = shop.get("meta") or {}
    min_order = float(meta.get("min_order") or 0)
    if min_order and total < min_order:
        return None, f"الحد الأدنى للطلب {('%.2f' % min_order).rstrip('0').rstrip('.')} ريال. أضف منتجات أكثر."
    fee = float(meta.get("delivery_fee") or 0)
    if fee > 0:
        lines.append({"id": 0, "name": "رسوم التوصيل", "price": round(fee, 2), "qty": 1, "line_total": round(fee, 2)})
        total += fee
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


def award_referral(new_shop_id, referrer_shop_id):
    """Give the referring shop REFERRAL_BONUS points for a new shop. Returns (referrer_shop, bonus) or (None, 0)."""
    try:
        new_shop_id, referrer_shop_id = int(new_shop_id), int(referrer_shop_id)
    except Exception:
        return None, 0
    if new_shop_id == referrer_shop_id:
        return None, 0
    ref = db.get_shop(referrer_shop_id)
    new = db.get_shop(new_shop_id)
    if not ref or not new:
        return None, 0
    if ref["owner_tg"] and new["owner_tg"] and ref["owner_tg"] == new["owner_tg"]:
        return None, 0
    bonus = int(cfg.REFERRAL_BONUS)
    row = db.ex("""INSERT INTO referrals(referrer_shop,referred_shop,bonus) VALUES(%s,%s,%s)
                  ON CONFLICT (referred_shop) DO NOTHING RETURNING id""", (ref["id"], new["id"], bonus))
    if not row:
        return None, 0
    db.ex("UPDATE shops SET points=COALESCE(points,0)+%s WHERE id=%s", (bonus, ref["id"]))
    db.ex("UPDATE shops SET referred_by=%s WHERE id=%s", (ref["id"], new["id"]))
    return db.get_shop(ref["id"]), bonus


def referral_stats(shop):
    cnt = db.q1("SELECT COUNT(*) AS c FROM referrals WHERE referrer_shop=%s", (shop["id"],))["c"]
    return {"points": int(shop.get("points") or 0), "count": cnt, "bonus": int(cfg.REFERRAL_BONUS)}


def referral_link(shop):
    return f"https://t.me/{cfg.BOT_USERNAME}?start=ref_{shop['code']}"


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
