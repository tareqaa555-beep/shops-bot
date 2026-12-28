import html as htmllib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

import httpx

import ai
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


async def save_product_photo_bytes(pid, data, mime="image/jpeg"):
    if not data or len(data) > 5 * 1024 * 1024:
        return False
    try:
        db.ex("""INSERT INTO product_photos(product_id,mime,data,updated_at) VALUES(%s,%s,%s,now())
                 ON CONFLICT (product_id) DO UPDATE SET mime=EXCLUDED.mime, data=EXCLUDED.data, updated_at=now()""",
             (pid, mime or "image/jpeg", data))
        return True
    except Exception:
        log.exception("save_product_photo_bytes failed")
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


def shop_cats(shop):
    """أقسام المتجر التي حددها صاحب المتجر (shops.meta.cats) بالترتيب."""
    meta = (shop or {}).get("meta") or {}
    raw = meta.get("cats") or []
    out = []
    if isinstance(raw, list):
        for c in raw:
            c = str(c).strip()[:40]
            if c and c not in out:
                out.append(c)
    return out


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
    cats = shop_cats(shop)
    for p in products:
        c = (p.get("category") or "").strip()
        if c and c not in cats:
            cats.append(c)
    data = {
        "code": shop["code"],
        "name": shop["name"],
        "category": cfg.CATEGORIES.get(shop["category"], shop["category"]),
        "city": shop["city"] or "",
        "phone": shop["phone"] or "",
        "open": open_,
        "products": products,
        "cats": cats,
        "rating": shop_rating(shop["id"]),
    }
    data.update(shop_prefs(shop))
    return data


def create_order(shop, payload):
    """Validate and create an order. Returns (order, error)."""
    if not db.shop_open(shop):
        return None, "المتجر متوقف حالياً ولا يستقبل طلبات جديدة."
    name = (payload.get("name") or "").strip()[:80]
    phone = (payload.get("phone") or "").strip()[:30]
    customer_tg = payload.get("tg_id") or None
    try:
        customer_tg = int(customer_tg) if customer_tg else None
    except Exception:
        customer_tg = None
    coupon_in = (payload.get("coupon") or payload.get("coupon_code") or "").strip().upper()[:32]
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
    discount = 0.0
    coupon_code = ""
    if coupon_in:
        cop, discount, cerr = coupon_check(shop, coupon_in, total - fee)
        if cerr:
            return None, cerr
        coupon_code = cop["code"]
        lines.append({"id": 0, "name": f"خصم كوبون {coupon_code}", "price": -round(discount, 2), "qty": 1, "line_total": -round(discount, 2)})
        total -= discount
        db.ex("UPDATE coupons SET used=used+1 WHERE id=%s", (cop["id"],))
    total = round(max(0.0, total), 2)
    code = db.new_order_code()
    logj = [{"status": "new", "at": now_utc().isoformat()}]
    order = db.ex("""INSERT INTO orders(shop_id,code,customer_name,customer_phone,address,note,total,items,status,log,customer_tg,coupon_code,discount)
                     VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,'new',%s::jsonb,%s,%s,%s) RETURNING *""",
                  (shop["id"], code, name, phone, address, note, total,
                   json.dumps(lines, ensure_ascii=False), json.dumps(logj, ensure_ascii=False),
                   customer_tg, coupon_code, round(discount, 2)))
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


# ---------------- AI assistant helpers: import from link, image fetch, reports ----------------

UA = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0.0.0 Mobile Safari/537.36")


async def fetch_url(url, timeout=20):
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as c:
            r = await c.get(url, headers={"User-Agent": UA, "Accept-Language": "ar,en;q=0.8",
                                          "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"})
        if r.status_code != 200:
            return None, None
        ct = (r.headers.get("content-type") or "").lower()
        if "text" not in ct and "json" not in ct and ct:
            return None, None
        return r.text[:600000], str(r.url)
    except Exception as e:
        log.info("fetch_url failed %s: %s", url, str(e)[:120])
        return None, None


async def fetch_image(url, timeout=20):
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as c:
            r = await c.get(url, headers={"User-Agent": UA})
        if r.status_code != 200:
            return None, None
        ct = (r.headers.get("content-type") or "").lower()
        if not ct.startswith("image/") or len(r.content) > 5 * 1024 * 1024 or len(r.content) < 200:
            return None, None
        return r.content, ct.split(";")[0]
    except Exception:
        return None, None


def _abs_url(base, u):
    if not u or not isinstance(u, str):
        return ""
    u = u.strip()
    if u.startswith("//"):
        u = "https:" + u
    if u.startswith("data:"):
        return ""
    try:
        out = urljoin(base, u)
        return out if urlparse(out).scheme in ("http", "https") else ""
    except Exception:
        return ""


def _ld_price(offers):
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if not isinstance(offers, dict):
        return 0
    for k in ("price", "lowPrice", "highPrice"):
        v = offers.get(k)
        if v not in (None, ""):
            try:
                return float(str(v).replace(",", "").strip())
            except Exception:
                pass
    return 0


def _ld_images(img):
    out = []
    if isinstance(img, str):
        out.append(img)
    elif isinstance(img, list):
        for x in img:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict) and x.get("url"):
                out.append(x["url"])
    elif isinstance(img, dict) and img.get("url"):
        out.append(img["url"])
    return out


def _walk_ld(node, found):
    if isinstance(node, list):
        for x in node:
            _walk_ld(x, found)
        return
    if not isinstance(node, dict):
        return
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    if any(str(x) == "Product" for x in types):
        name = node.get("name")
        if name:
            imgs = []
            for x in _ld_images(node.get("image")):
                imgs.append(x)
            found.append({"name": str(name).strip()[:80], "price": _ld_price(node.get("offers")),
                          "description": str(node.get("description") or "").strip()[:400],
                          "images": imgs, "base": ""})
    for k in ("itemListElement", "item", "hasVariant", "mainEntity", "products"):
        if k in node:
            _walk_ld(node[k], found)


def _meta(html_text, patterns):
    for pat in patterns:
        m = re.search(pat, html_text, re.I | re.S)
        if m and m.group(1).strip():
            return htmllib.unescape(m.group(1).strip())
    return ""


def extract_products(html_text, base_url):
    """Heuristic extraction from HTML. Returns {items, title, price, desc, images}."""
    ld = []
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html_text, re.I | re.S):
        try:
            data = json.loads(m.group(1).strip())
            _walk_ld(data, ld)
        except Exception:
            continue
    imgs = []
    for m in re.finditer(r'<img[^>]+(?:data-src|data-lazy-src|src)=["\']([^"\']+)["\']', html_text, re.I):
        u = _abs_url(base_url, m.group(1))
        if u and u not in imgs and not re.search(r'(logo|icon|sprite|avatar|payment|flag)', u, re.I):
            imgs.append(u)
    og_img = _meta(html_text, [r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
                               r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']'])
    if og_img:
        og_img = _abs_url(base_url, og_img)
        if og_img and og_img not in imgs:
            imgs.insert(0, og_img)
    items = []
    for it in ld[:12]:
        pics = [_abs_url(base_url, x) for x in it.get("images") or []]
        pics = [x for x in pics if x]
        items.append({"name": it["name"], "price": float(it.get("price") or 0),
                      "description": it.get("description") or "",
                      "image": pics[0] if pics else (og_img or (imgs[0] if imgs else ""))})
    title = (_meta(html_text, [r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
                               r'<meta[^>]+name=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']'])
             or _meta(html_text, [r'<title[^>]*>(.*?)</title>']))
    desc = _meta(html_text, [r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']',
                             r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']'])
    price_s = _meta(html_text, [r'<meta[^>]+property=["\']product:price:amount["\'][^>]+content=["\']([^"\']+)["\']',
                                r'<meta[^>]+property=["\']og:price:amount["\'][^>]+content=["\']([^"\']+)["\']',
                                r'<meta[^>]+itemprop=["\']price["\'][^>]+content=["\']([^"\']+)["\']',
                                r'itemprop=["\']price["\'][^>]*content=["\']([^"\']+)["\']'])
    try:
        price = float(re.sub(r'[^0-9.]', '', price_s)) if price_s else 0
    except Exception:
        price = 0
    return {"items": items, "title": title, "price": price, "desc": desc, "images": imgs}


def visible_text(html_text):
    t = re.sub(r'<(script|style|noscript|svg)[^>]*>.*?</\1>', ' ', html_text, flags=re.I | re.S)
    t = re.sub(r'<[^>]+>', ' ', t)
    t = htmllib.unescape(t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t


async def import_from_url(url):
    """Fetch a product/store page and return (items, error). Items: [{name, price, description, image}]."""
    html_text, final_url = await fetch_url(url)
    if not html_text:
        return None, "ما قدرت أفتح الرابط. تأكد أنه رابط عام صحيح (مو واتساب ولا فيسبوك)."
    base = final_url or url
    ex = extract_products(html_text, base)
    items = list(ex["items"])
    if not items and ex["title"] and (ex["price"] > 0 or len(ex["desc"]) > 30):
        items = [{"name": ex["title"][:80], "price": ex["price"], "description": ex["desc"][:400],
                  "image": ex["images"][0] if ex["images"] else ""}]
    if not items:
        if not ai.available():
            return None, "ما لقيت بيانات منتج واضحة في الرابط."
        parsed = await ai.parse_products_from_text(visible_text(html_text)[:9000], base)
        if not parsed:
            return None, "ما قدرت أطلع منتجات من الرابط."
        for i, it in enumerate(parsed):
            img = ""
            if len(parsed) == 1 and ex["images"]:
                img = ex["images"][0]
            elif i < len(ex["images"]):
                img = ex["images"][i]
            it["image"] = img
            items.append(it)
    if not items:
        return None, "ما لقيت منتجات في الرابط."
    clean = []
    for it in items[:12]:
        clean.append({"name": str(it.get("name") or "").strip()[:80],
                      "price": round(float(it.get("price") or 0), 2),
                      "description": str(it.get("description") or "").strip()[:400],
                      "image": it.get("image") or ""})
    return [x for x in clean if x["name"]], None


def shop_report_stats(shop, days=30):
    since = now_utc() - timedelta(days=days)
    orders = db.q("SELECT * FROM orders WHERE shop_id=%s AND created_at >= %s ORDER BY id DESC", (shop["id"], since))
    valid = [o for o in orders if o["status"] != "cancelled"]
    revenue = sum(float(o["total"] or 0) for o in valid)
    new_orders = sum(1 for o in orders if o["status"] == "new")
    by_prod = {}
    for o in valid:
        for it in (o.get("items") or []):
            try:
                pid = int(it.get("id") or 0)
            except Exception:
                pid = 0
            if pid <= 0:
                continue
            name = it.get("name") or str(pid)
            cur = by_prod.setdefault(name, {"qty": 0, "rev": 0.0})
            cur["qty"] += int(it.get("qty") or 0)
            cur["rev"] += float(it.get("line_total") or 0)
    top = sorted(by_prod.items(), key=lambda kv: (kv[1]["qty"], kv[1]["rev"]), reverse=True)
    prods = db.q("SELECT id, name FROM products WHERE shop_id=%s AND active ORDER BY id", (shop["id"],))
    sold_names = set(by_prod.keys())
    today = now_utc().astimezone(ADEN).date()
    vis = db.q1("SELECT COALESCE(SUM(count),0) AS c FROM shop_visits WHERE shop_id=%s AND day > %s", (shop["id"], today - timedelta(days=days)))
    visitors = int((vis or {}).get("c") or 0)
    stagnant = [p["name"] for p in prods if p["name"] not in sold_names]
    return {
        "days": days,
        "orders": len(orders),
        "valid_orders": len(valid),
        "revenue": round(revenue, 2),
        "avg_order": round(revenue / len(valid), 2) if valid else 0,
        "new_orders": new_orders,
        "top": [{"name": k, "qty": v["qty"], "rev": round(v["rev"], 2)} for k, v in top[:5]],
        "products": len(prods),
        "stagnant": stagnant[:10],
        "stagnant_count": len(stagnant),
        "visitors": visitors,
        "visitors_daily": round(visitors / max(1, days), 1),
    }


def shop_rating(shop_id):
    row = db.q1("SELECT COUNT(*) AS c, AVG(stars)::float AS a FROM ratings WHERE shop_id=%s", (shop_id,))
    if not row or not row["c"]:
        return {"avg": 0.0, "count": 0}
    return {"avg": round(float(row["a"] or 0), 2), "count": int(row["c"])}


def track_visit(shop_id):
    try:
        today = now_utc().astimezone(ADEN).date()
        db.ex("""INSERT INTO shop_visits(shop_id,day,count) VALUES(%s,%s,1)
                 ON CONFLICT (shop_id,day) DO UPDATE SET count=shop_visits.count+1""", (shop_id, today))
    except Exception:
        log.exception("track_visit failed")


def coupon_check(shop, code, subtotal):
    """Validate a coupon for a shop and subtotal. Returns (coupon_row, discount, error)."""
    code = (code or "").strip().upper()
    if not code:
        return None, 0.0, "اكتب كود الخصم."
    cop = db.q1("SELECT * FROM coupons WHERE shop_id=%s AND UPPER(code)=%s", (shop["id"], code))
    if not cop or not cop.get("active"):
        return None, 0.0, "كود الخصم غير صحيح."
    if cop.get("max_uses") and int(cop["used"] or 0) >= int(cop["max_uses"]):
        return None, 0.0, "انتهى استخدام هذا الكوبون."
    min_t = float(cop.get("min_total") or 0)
    if min_t and float(subtotal) < min_t:
        return None, 0.0, f"الكوبون يعمل للطلبات من {('%.2f' % min_t).rstrip('0').rstrip('.')} ريال."
    val = float(cop.get("value") or 0)
    discount = round(float(subtotal) * val / 100.0, 2) if cop.get("kind") == "pct" else float(val)
    discount = round(min(discount, float(subtotal)), 2)
    if discount <= 0:
        return None, 0.0, "الكوبون غير صالح."
    return cop, discount, None


def coupon_label(cop):
    v = float(cop.get("value") or 0)
    vs = ("%.2f" % v).rstrip("0").rstrip(".")
    return (f"{vs}%" if cop.get("kind") == "pct" else f"{vs} ريال")


def normalize_phone(phone):
    d = re.sub(r"[^0-9]", "", str(phone or ""))
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("0"):
        d = "967" + d[1:]
    elif len(d) == 9 and d.startswith("7"):
        d = "967" + d
    return d


ORDER_WA_MSGS = {
    "new": "مرحباً {name}، وصلنا طلبك #{code} من {shop} بمبلغ {total} ريال. طلبك قيد التأكيد وراح نبدأ تجهيزه قريباً.",
    "processing": "مرحباً {name}، طلبك #{code} من {shop} قيد التجهيز الآن. بنبلغك أول ما يخرج للتوصيل.",
    "delivered": "مرحباً {name}، تم تسليم طلبك #{code} من {shop}. شكراً لثقتك! تقييمك يهمنا.",
    "cancelled": "مرحباً {name}، نأسف لإلغاء طلبك #{code} من {shop}. تواصل معنا لأي استفسار.",
}


def wa_customer_link(shop, order):
    """wa.me link to message the customer with a ready Arabic message for the order status."""
    num = normalize_phone(order.get("customer_phone"))
    if len(num) < 10:
        return ""
    tpl = ORDER_WA_MSGS.get(order.get("status"), ORDER_WA_MSGS["new"])
    total = float(order.get("total") or 0)
    ts = ("%.2f" % total).rstrip("0").rstrip(".")
    msg = tpl.format(name=(order.get("customer_name") or "").strip() or "عميل", code=order.get("code", ""),
                     shop=shop.get("name", ""), total=ts)
    from urllib.parse import quote
    return "https://wa.me/" + num + "?text=" + quote(msg)


def broadcast_targets(shop_id):
    rows = db.q("""SELECT DISTINCT customer_tg FROM orders
                   WHERE shop_id=%s AND customer_tg IS NOT NULL
                   ORDER BY customer_tg""", (shop_id,))
    shop = db.get_shop(shop_id)
    owner = shop["owner_tg"] if shop else None
    return [r["customer_tg"] for r in rows if r["customer_tg"] and r["customer_tg"] != owner]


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
