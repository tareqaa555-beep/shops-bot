import json
import logging
from datetime import datetime, timedelta, timezone

from urllib.parse import quote

import config as cfg
import db
import logic
import tg

log = logging.getLogger("shops.bot")

ADEN = timezone(timedelta(hours=3))


def fmt_price(v):
    try:
        f = float(v or 0)
        return str(int(f)) if f == int(f) else f"{f:.2f}"
    except Exception:
        return "0"


def now_utc():
    return datetime.now(timezone.utc)


def local_date(dt):
    if not dt:
        return "-"
    return dt.astimezone(ADEN).strftime("%Y-%m-%d")


def store_url(shop):
    return f"{cfg.APP_BASE}/s/{shop['code']}"


def public_link(shop):
    if cfg.BOT_USERNAME:
        return f"https://t.me/{cfg.BOT_USERNAME}?start=shop_{shop['code']}"
    return store_url(shop)


def qr_url(shop):
    return f"{cfg.APP_BASE}/qr/{shop['code']}.png"


def shop_plan_text(shop):
    now = now_utc()
    status = shop["status"]
    if status == "trial":
        if shop["trial_ends_at"] and shop["trial_ends_at"] > now:
            days = max(0, (shop["trial_ends_at"] - now).days)
            return f"🧪 تجربة مجانية — بقي {days} يوم (تنتهي {local_date(shop['trial_ends_at'])})"
        return "⌛ انتهت التجربة المجانية — جدّد الاشتراك"
    if status == "active":
        if shop["plan_expires_at"]:
            days = max(0, (shop["plan_expires_at"] - now).days)
            return f"✅ اشتراك فعّال — بقي {days} يوم (ينتهي {local_date(shop['plan_expires_at'])})"
        return "✅ اشتراك فعّال"
    if status == "paused":
        return "⏸️ المتجر موقوف مؤقتاً من قبلك"
    return "⌛ الاشتراك منتهي — جدّد لتستمر"


def dashboard(tg_id, shop):
    cnt = db.q1("SELECT COUNT(*) AS c FROM products WHERE shop_id=%s", (shop["id"],))["c"]
    new_orders = db.q1("SELECT COUNT(*) AS c FROM orders WHERE shop_id=%s AND status='new'", (shop["id"],))["c"]
    lim = db.product_limit(shop)
    lim_txt = "غير محدود" if lim == 0 else str(lim)
    pts = int(shop.get("points") or 0)
    text = (f"🏪 <b>{tg.esc(shop['name'])}</b>\n"
            f"{shop_plan_text(shop)}\n"
            f"🛍 المنتجات: {cnt} / {lim_txt}\n"
            f"🧾 الطلبات الجديدة: {new_orders}\n"
            f"🎁 نقاطك: {pts}\n\n"
            f"اختر ما تريد:")
    rows = [
        [tg.btn("🛍 المنتجات", callback_data="prod:list:0"), tg.btn(f"🧾 الطلبات ({new_orders})", callback_data="orders:list:0")],
        [tg.btn("➕ إضافة منتج", callback_data="prod:add"), tg.btn("🔗 رابط المتجر و QR", callback_data="link")],
        [tg.btn("🎨 تخصيص المتجر", callback_data="cust:home"), tg.btn("✏️ الإعدادات", callback_data="settings")],
        [tg.btn(f"🎁 الإحالة والنقاط ({pts})", callback_data="ref:home"), tg.btn("💳 الاشتراك", callback_data="sub")],
        [tg.btn("📱 فتح المتجر", url=store_url(shop))],
    ]
    return text, tg.kb(rows)


async def send_dashboard(tg_id, shop, edit_message_id=None):
    text, markup = dashboard(tg_id, shop)
    if edit_message_id:
        await tg.edit_message(tg_id, edit_message_id, text, markup)
    else:
        await tg.send_message(tg_id, text, markup)


def cmd_help():
    return ("<b>بوت المتاجر اليمنية</b> 🏪\n\n"
            "صار عندك متجر إلكتروني كامل:\n"
            "• ضيف منتجاتك بالصور والأسعار\n"
            "• ارسل رابط المتجر لعملائك\n"
            "• الطلبات تجيك مباشرة على تلغرام\n\n"
            "الأوامر:\n"
            "/start — لوحة متجرك\n"
            "/menu — القائمة الرئيسية\n"
            "/help — المساعدة")


WELCOME_NEW = ("أهلاً بك في <b>بوت المتاجر اليمنية</b> 🏪\n\n"
               "اصنع متجرك الإلكتروني في دقيقة واحدة:\n"
               "أضف منتجاتك، انشر رابط متجرك، وخلّ الطلبات تجيك على تلغرام.\n\n"
               "🎁 تجربة مجانية 14 يوماً بدون أي دفع.")


async def show_welcome(tg_id, first_name=""):
    markup = tg.kb([[tg.btn("🏪 إنشاء متجري", callback_data="reg:start")]])
    await tg.send_message(tg_id, WELCOME_NEW, markup)


async def handle_start(msg):
    tg_id = msg["from"]["id"]
    text = msg.get("text") or ""
    parts = text.split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""
    shop = db.get_shop_by_owner(tg_id)
    if payload.startswith("shop_"):
        code = payload[5:]
        s = db.get_shop_by_code(code)
        if s:
            await show_store_card(tg_id, s)
            return
    if payload.startswith("ref_"):
        code = payload[4:]
        ref = db.get_shop_by_code(code)
        if shop:
            await send_dashboard(tg_id, shop)
            return
        if ref:
            db.set_state(tg_id, "reg_name", {"ref_by": ref["id"], "ref_name": ref["name"]})
            await tg.send_message(tg_id,
                                  f"🎁 وصلت عبر دعوة متجر <b>{tg.esc(ref['name'])}</b>.\n"
                                  f"أنشئ متجرك الإلكتروني الآن — صاحب الدعوة يحصل على {cfg.REFERRAL_BONUS} نقطة عند إكمال متجرك.")
            await tg.send_message(tg_id, "✍️ اكتب اسم متجرك كما سيظهر للعملاء:")
            return
    if shop:
        db.clear_state(tg_id)
        await send_dashboard(tg_id, shop)
    else:
        await show_welcome(tg_id)


async def show_store_card(tg_id, shop):
    await tg_shop_home(tg_id, shop)


# ---------------- registration ----------------

async def reg_start(tg_id):
    shop = db.get_shop_by_owner(tg_id)
    if shop:
        await send_dashboard(tg_id, shop)
        return
    st = db.get_state(tg_id)
    keep = {}
    if st and (st["state"] or "") == "reg_name" and (st["data"] or {}).get("ref_by"):
        keep = {"ref_by": st["data"]["ref_by"], "ref_name": st["data"].get("ref_name") or ""}
    db.set_state(tg_id, "reg_name", keep)
    await tg.send_message(tg_id, "✍️ اكتب اسم متجرك كما سيظهر للعملاء:")


def category_kb():
    items = list(cfg.CATEGORIES.items())
    rows = []
    for i in range(0, len(items), 2):
        rows.append([tg.btn(label, callback_data=f"cat:{key}") for key, label in items[i:i+2]])
    return tg.kb(rows)


async def reg_cat(tg_id, key):
    if key not in cfg.CATEGORIES:
        return
    st = db.get_state(tg_id)
    if not st or st["state"] != "reg_cat" or not (st["data"] or {}).get("name"):
        return
    data = (st["data"] if st else {}) or {}
    data["category"] = key
    db.set_state(tg_id, "reg_phone", data)
    markup = {"keyboard": [[{"text": "📱 مشاركة رقم جوالي", "request_contact": True}]], "resize_keyboard": True, "one_time_keyboard": True}
    await tg.send_message(tg_id, "📞 أرسل رقم جوالك للتواصل (أو اكتبه):", markup)


async def reg_phone(tg_id, msg):
    st = db.get_state(tg_id)
    if not st or st["state"] != "reg_phone" or not (st["data"] or {}).get("name"):
        return
    data = (st["data"] if st else {}) or {}
    phone = ""
    if msg.get("contact"):
        phone = msg["contact"].get("phone_number") or ""
    else:
        phone = (msg.get("text") or "").strip()
    phone = phone.replace(" ", "")
    if len(phone) < 7:
        await tg.send_message(tg_id, "رقم غير واضح، أرسله مرة ثانية:")
        return
    data["phone"] = phone
    db.set_state(tg_id, "reg_city", data)
    rows = [[tg.btn(c, callback_data=f"city:{i}") for i, c in enumerate(cfg.CITIES[:3])],
            [tg.btn(c, callback_data=f"city:{i}") for i, c in enumerate(cfg.CITIES[3:6])],
            [tg.btn(cfg.CITIES[6], callback_data="city:6")]]
    await tg.send_message(tg_id, "📍 اختر مدينتك:", tg.kb(rows))


async def reg_city(tg_id, idx):
    st = db.get_state(tg_id)
    if not st or st["state"] != "reg_city" or not (st["data"] or {}).get("name"):
        return
    data = (st["data"] if st else {}) or {}
    try:
        city = cfg.CITIES[int(idx)]
    except Exception:
        city = "أخرى"
    data["city"] = city
    if city == "أخرى":
        await tg.send_message(tg_id, "✍️ اكتب اسم مدينتك:")
        db.set_state(tg_id, "reg_city_text", data)
        return
    await create_shop_from_state(tg_id, data, msg_from=None)


async def create_shop_from_state(tg_id, data, msg_from=None):
    existing = db.get_shop_by_owner(tg_id)
    if existing:
        db.clear_state(tg_id)
        await send_dashboard(tg_id, existing)
        return
    name = (data.get("name") or "متجري").strip()
    settings = {k: db.setting(k, v) for k, v in cfg.DEFAULT_SETTINGS.items()}
    trial_days = int(settings.get("trial_days") or 14)
    max_products = int(settings.get("trial_max_products") or 30)
    code = db.new_shop_code()
    trial_ends = now_utc() + timedelta(days=trial_days)
    owner_name = data.get("owner_name") or ""
    if not owner_name and msg_from:
        owner_name = (msg_from.get("first_name") or "") + (" " + msg_from.get("last_name") if msg_from.get("last_name") else "")
    shop = db.ex("""INSERT INTO shops(code,name,category,city,phone,owner_tg,owner_name,plan,status,trial_ends_at,max_products)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,'trial','trial',%s,%s) RETURNING *""",
                 (code, name, data.get("category", "other"), data.get("city", ""), data.get("phone", ""), tg_id,
                  owner_name.strip(), trial_ends, max_products))
    db.clear_state(tg_id)
    await tg.send_message(tg_id, f"🎉 مبروك! متجر <b>{tg.esc(shop['name'])}</b> صار جاهز.\nتجربتك المجانية {trial_days} يوماً.")
    ref_by = data.get("ref_by")
    if ref_by:
        try:
            ref_shop, bonus = logic.award_referral(shop["id"], ref_by)
            if ref_shop and ref_shop.get("owner_tg"):
                await tg.send_message(ref_shop["owner_tg"],
                                      f"🎉 متجر <b>{tg.esc(shop['name'])}</b> انضم عبر رابط الإحالة تبعك.\n"
                                      f"حصلت على <b>{bonus} نقطة</b>! مجموع نقاطك: {int(ref_shop.get('points') or 0)}.",
                                      tg.kb([[tg.btn("🎁 الإحالة والنقاط", callback_data="ref:home")]]))
        except Exception:
            log.exception("award_referral failed")
    await send_dashboard(tg_id, shop)
    await send_link_card(tg_id, shop)
    await notify_admin_new_shop(shop)


async def send_link_card(tg_id, shop):
    text = (f"🔗 <b>رابط متجرك</b>\n\n"
            f"شارك هذا الرابط مع عملائك:\n<code>{tg.esc(public_link(shop))}</code>\n\n"
            f"أو رابط المتجر المباشر:\n<code>{tg.esc(store_url(shop))}</code>\n\n"
            f"📷 رمز QR مرفق — اطبعه وعلّقه في المحل.")
    markup = tg.kb([[tg.btn("📱 فتح المتجر", url=store_url(shop))]])
    sent = None
    try:
        sent = await tg.send_photo(tg_id, qr_url(shop), caption=text, reply_markup=markup)
    except Exception:
        sent = None
    if not sent or not sent.get("ok"):
        await tg.send_message(tg_id, text, markup)


async def show_referral(tg_id, shop, edit_message_id=None):
    st = logic.referral_stats(shop)
    link = logic.referral_link(shop)
    share_text = "أنشئ متجرك الإلكتروني في دقيقة عبر بوت المتاجر اليمنية 🏪"
    share_url = f"https://t.me/share/url?url={quote(link, safe='')}&text={quote(share_text, safe='')}"
    text = (f"🎁 <b>الإحالة والنقاط</b>\n\n"
            f"نقاطك: <b>{st['points']}</b>\n"
            f"متاجر انضمت عبر دعوتك: <b>{st['count']}</b>\n\n"
            f"شارك رابطك مع أصحاب المحلات. كل متجر ينشئ حسابه عبر رابطك يحصل متجرك على <b>{st['bonus']} نقطة</b>.\n\n"
            f"رابط الإحالة:\n<code>{tg.esc(link)}</code>")
    rows = [[tg.btn("📤 مشاركة رابط الإحالة", url=share_url)],
            [tg.btn("🏠 الرئيسية", callback_data="menu:home")]]
    if edit_message_id:
        res = await tg.edit_message(tg_id, edit_message_id, text, tg.kb(rows))
        if res and res.get("ok"):
            return
    await tg.send_message(tg_id, text, tg.kb(rows))


async def notify_admin_new_shop(shop):
    if not cfg.ADMIN_TG:
        return
    cat = cfg.CATEGORIES.get(shop["category"], shop["category"])
    text = (f"🏪 <b>متجر جديد انضم للمنصة</b>\n"
            f"الاسم: {tg.esc(shop['name'])}\n"
            f"النوع: {tg.esc(cat)}\n"
            f"المدينة: {tg.esc(shop['city'])}\n"
            f"الهاتف: {tg.esc(shop['phone'])}\n"
            f"صاحب المحل: {tg.esc(shop['owner_name'])} — <code>{shop['owner_tg']}</code>\n"
            f"الكود: <code>{shop['code']}</code>")
    await tg.send_message(cfg.ADMIN_TG, text)


# ---------------- products ----------------

async def products_list(tg_id, shop, page=0):
    page = max(0, int(page or 0))
    per = 10
    total = db.q1("SELECT COUNT(*) AS c FROM products WHERE shop_id=%s", (shop["id"],))["c"]
    rows_db = db.q("SELECT * FROM products WHERE shop_id=%s ORDER BY active DESC, id DESC LIMIT %s OFFSET %s",
                   (shop["id"], per, page * per))
    if not rows_db:
        text = "🛍 ما عندك منتجات بعد.\nاضغط «➕ إضافة منتج» وابدأ."
        markup = tg.kb([[tg.btn("➕ إضافة منتج", callback_data="prod:add")], [tg.btn("🏠 الرئيسية", callback_data="menu:home")]])
        await tg.send_message(tg_id, text, markup)
        return
    lim = db.product_limit(shop)
    text = f"🛍 <b>منتجاتك</b> ({total}" + (f"/{lim}" if lim else "") + ")\nاضغط على المنتج للتعديل:"
    rows = []
    for p in rows_db:
        mark = "" if p["active"] else "⏸ "
        rows.append([tg.btn(f"{mark}{p['name']} — {fmt_price(p['price'])} ريال", callback_data=f"prod:view:{p['id']}")])
    nav = []
    if page > 0:
        nav.append(tg.btn("⬅️ السابق", callback_data=f"prod:list:{page-1}"))
    if (page + 1) * per < total:
        nav.append(tg.btn("التالي ➡️", callback_data=f"prod:list:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([tg.btn("➕ إضافة منتج", callback_data="prod:add"), tg.btn("🏠 الرئيسية", callback_data="menu:home")])
    await tg.send_message(tg_id, text, tg.kb(rows))


async def prod_view(tg_id, shop, pid):
    p = db.q1("SELECT * FROM products WHERE id=%s AND shop_id=%s", (pid, shop["id"]))
    if not p:
        await tg.answer_cb("", "المنتج غير موجود")
        return
    text = (f"🛍 <b>{tg.esc(p['name'])}</b>\n"
            f"السعر: {fmt_price(p['price'])} ريال\n"
            + (f"الوصف: {tg.esc(p['description'])}\n" if p["description"] else "")
            + f"الحالة: {'فعّال' if p['active'] else 'موقوف'}")
    rows = [
        [tg.btn("✏️ تعديل الاسم", callback_data=f"prod:ename:{p['id']}"), tg.btn("💰 تعديل السعر", callback_data=f"prod:eprice:{p['id']}")],
        [tg.btn("🖼 تغيير الصورة", callback_data=f"prod:ephoto:{p['id']}"), tg.btn("⏸ إيقاف" if p["active"] else "▶️ تشغيل", callback_data=f"prod:toggle:{p['id']}")],
        [tg.btn("🗑 حذف المنتج", callback_data=f"prod:del:{p['id']}"), tg.btn("⬅️ للمنتجات", callback_data="prod:list:0")],
    ]
    await tg.send_message(tg_id, text, tg.kb(rows))


async def prod_add_start(tg_id, shop):
    if not db.shop_open(shop):
        await tg.send_message(tg_id, "⌛ متجرك متوقف أو اشتراكه منتهي. جدّد الاشتراك من «💳 الاشتراك» ثم أضف المنتجات.\n"
                                     + shop_plan_text(shop))
        return
    lim = db.product_limit(shop)
    cnt = db.q1("SELECT COUNT(*) AS c FROM products WHERE shop_id=%s", (shop["id"],))["c"]
    if lim and cnt >= lim:
        await tg.send_message(tg_id, f"وصلت الحد الأعلى للمنتجات ({lim}). ارقِ للباقة المتقدمة من «💳 الاشتراك» لإضافة المزيد.")
        return
    db.set_state(tg_id, "prod_name", {"shop_id": shop["id"]})
    await tg.send_message(tg_id, "✍️ اكتب اسم المنتج:")


async def prod_name_step(tg_id, text):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    name = text.strip()
    if len(name) < 2:
        await tg.send_message(tg_id, "الاسم قصير. اكتب اسم المنتج:")
        return
    data["name"] = name
    db.set_state(tg_id, "prod_price", data)
    await tg.send_message(tg_id, "💰 اكتب سعر المنتج بالريال (أرقام فقط):")


async def prod_price_step(tg_id, text):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    raw = text.replace(",", "").replace("ريال", "").strip()
    try:
        price = float(raw)
        if price <= 0:
            raise ValueError
    except Exception:
        await tg.send_message(tg_id, "السعر لازم رقم أكبر من صفر. اكتبه مرة ثانية:")
        return
    data["price"] = price
    db.set_state(tg_id, "prod_desc", data)
    await tg.send_message(tg_id, "📝 اكتب وصفاً قصيراً للمنتج (اختياري — أرسل «تخطي»):")


async def prod_desc_step(tg_id, text):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    if text.strip() not in ("تخطي", "تخطى", "skip", "-"):
        data["description"] = text.strip()[:500]
    db.set_state(tg_id, "prod_photo", data)
    await tg.send_message(tg_id, "📷 أرسل صورة المنتج (أو أرسل «تخطي»):")


async def prod_photo_step(tg_id, msg):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    text = (msg.get("text") or "").strip()
    file_id = ""
    if msg.get("photo"):
        file_id = msg["photo"][-1]["file_id"]
    elif text in ("تخطي", "تخطى", "skip", "-"):
        file_id = ""
    else:
        await tg.send_message(tg_id, "أرسل صورة المنتج أو كلمة «تخطي».")
        return
    shop = db.get_shop(data.get("shop_id")) or db.get_shop_by_owner(tg_id)
    if not shop:
        db.clear_state(tg_id)
        return
    p = db.ex("""INSERT INTO products(shop_id,name,price,description,photo_file_id,active)
                VALUES(%s,%s,%s,%s,%s,TRUE) RETURNING *""",
              (shop["id"], data.get("name", "منتج"), data.get("price", 0), data.get("description", ""), file_id))
    if file_id:
        await logic.save_product_photo(p["id"], file_id)
    db.clear_state(tg_id)
    await tg.send_message(tg_id, f"✅ تمت إضافة <b>{tg.esc(p['name'])}</b> إلى متجرك.")
    await complete_product_step(tg_id, shop)


async def complete_product_step(tg_id, shop):
    text, _ = dashboard(tg_id, shop)
    markup = tg.kb([[tg.btn("➕ منتج آخر", callback_data="prod:add")],
                    [tg.btn("🛍 منتجاتي", callback_data="prod:list:0"), tg.btn("🏠 الرئيسية", callback_data="menu:home")]])
    await tg.send_message(tg_id, "وش تبي بعد؟", markup)


async def prod_edit_name_step(tg_id, text):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    pid = data.get("pid")
    shop = db.get_shop(data.get("shop_id"))
    p = db.q1("SELECT * FROM products WHERE id=%s AND shop_id=%s", (pid, data.get("shop_id")))
    if not p:
        db.clear_state(tg_id)
        await tg.send_message(tg_id, "المنتج غير موجود.")
        return
    name = text.strip()
    if len(name) < 2:
        await tg.send_message(tg_id, "الاسم قصير. اكتب الاسم الجديد:")
        return
    db.ex("UPDATE products SET name=%s WHERE id=%s", (name, pid))
    db.clear_state(tg_id)
    await tg.send_message(tg_id, "✅ تم تعديل الاسم.")
    await prod_view(tg_id, shop, pid)


async def prod_edit_price_step(tg_id, text):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    pid = data.get("pid")
    shop = db.get_shop(data.get("shop_id"))
    p = db.q1("SELECT * FROM products WHERE id=%s AND shop_id=%s", (pid, data.get("shop_id")))
    if not p:
        db.clear_state(tg_id)
        await tg.send_message(tg_id, "المنتج غير موجود.")
        return
    raw = text.replace(",", "").replace("ريال", "").strip()
    try:
        price = float(raw)
        if price <= 0:
            raise ValueError
    except Exception:
        await tg.send_message(tg_id, "السعر لازم رقم أكبر من صفر. اكتبه مرة ثانية:")
        return
    db.ex("UPDATE products SET price=%s WHERE id=%s", (price, pid))
    db.clear_state(tg_id)
    await tg.send_message(tg_id, "✅ تم تعديل السعر.")
    await prod_view(tg_id, shop, pid)


async def prod_edit_photo_step(tg_id, msg):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    pid = data.get("pid")
    shop = db.get_shop(data.get("shop_id"))
    p = db.q1("SELECT * FROM products WHERE id=%s AND shop_id=%s", (pid, data.get("shop_id")))
    if not p:
        db.clear_state(tg_id)
        await tg.send_message(tg_id, "المنتج غير موجود.")
        return
    file_id = ""
    if msg.get("photo"):
        file_id = msg["photo"][-1]["file_id"]
    elif (msg.get("text") or "").strip() in ("تخطي", "تخطى", "skip"):
        db.ex("DELETE FROM product_photos WHERE product_id=%s", (pid,))
        db.ex("UPDATE products SET photo_file_id='' WHERE id=%s", (pid,))
        db.clear_state(tg_id)
        await tg.send_message(tg_id, "✅ تم حذف صورة المنتج.")
        await prod_view(tg_id, shop, pid)
        return
    else:
        await tg.send_message(tg_id, "أرسل صورة المنتج أو «تخطي».")
        return
    ok = await logic.save_product_photo(pid, file_id)
    db.ex("UPDATE products SET photo_file_id=%s WHERE id=%s", (file_id, pid))
    db.clear_state(tg_id)
    await tg.send_message(tg_id, "✅ تم تحديث صورة المنتج." if ok else "تعذّر تحميل الصورة، جرب مرة ثانية.")
    await prod_view(tg_id, shop, pid)


# ---------------- orders ----------------

async def orders_list(tg_id, shop, page=0):
    page = max(0, int(page or 0))
    per = 10
    total = db.q1("SELECT COUNT(*) AS c FROM orders WHERE shop_id=%s", (shop["id"],))["c"]
    rows_db = db.q("SELECT * FROM orders WHERE shop_id=%s ORDER BY id DESC LIMIT %s OFFSET %s",
                   (shop["id"], per, page * per))
    if not rows_db:
        await tg.send_message(tg_id, "🧾 ما وصلك طلبات بعد.\nشارك رابط متجرك مع عملائك ليبدأوا الطلب.",
                              tg.kb([[tg.btn("🔗 رابط المتجر", callback_data="link")], [tg.btn("🏠 الرئيسية", callback_data="menu:home")]]))
        return
    text = f"🧾 <b>الطلبات</b> ({total})\nاضغط على الطلب لعرضه وتحديث حالته:"
    rows = []
    for o in rows_db:
        st = cfg.ORDER_STATUS.get(o["status"], o["status"])
        rows.append([tg.btn(f"{o['code']} — {o['customer_name'] or 'عميل'} — {fmt_price(o['total'])} ريال ({st})",
                            callback_data=f"order:view:{o['id']}")])
    nav = []
    if page > 0:
        nav.append(tg.btn("⬅️ السابق", callback_data=f"orders:list:{page-1}"))
    if (page + 1) * per < total:
        nav.append(tg.btn("التالي ➡️", callback_data=f"orders:list:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([tg.btn("🏠 الرئيسية", callback_data="menu:home")])
    await tg.send_message(tg_id, text, tg.kb(rows))


def order_text(o, shop_name=""):
    lines = [f"🧾 <b>طلب #{o['code']}</b>"]
    if shop_name:
        lines.append(f"من {tg.esc(shop_name)}")
    lines += [f"👤 {tg.esc(o['customer_name'] or 'عميل')}",
              f"📞 {tg.esc(o['customer_phone'] or '-')}"]
    if o["address"]:
        lines.append(f"📍 {tg.esc(o['address'])}")
    if o["note"]:
        lines.append(f"📝 {tg.esc(o['note'])}")
    lines.append("— — —")
    for it in (o["items"] or []):
        lines.append(f"• {it.get('qty', 1)}× {tg.esc(it.get('name', ''))} — {fmt_price(it.get('line_total', it.get('price', 0) * it.get('qty', 1)))} ريال")
    lines.append(f"الإجمالي: <b>{fmt_price(o['total'])} ريال</b>")
    lines.append(f"الحالة: {cfg.ORDER_STATUS.get(o['status'], o['status'])}")
    return "\n".join(lines)


def order_buttons(o):
    st = o["status"]
    btns = []
    if st != "processing":
        btns.append(tg.btn("⏳ قيد التجهيز", callback_data=f"order:st:{o['id']}:processing"))
    if st != "delivered":
        btns.append(tg.btn("✅ تم التسليم", callback_data=f"order:st:{o['id']}:delivered"))
    if st != "cancelled":
        btns.append(tg.btn("❌ إلغاء", callback_data=f"order:st:{o['id']}:cancelled"))
    rows = [btns[:2], btns[2:]] if len(btns) > 2 else ([btns] if btns else [])
    return tg.kb([r for r in rows if r])


async def notify_owner_new_order(shop, order, customer_tg=None):
    if not shop.get("owner_tg"):
        return
    text = "🛒 <b>طلب جديد!</b>\n\n" + order_text(order)
    await tg.send_message(shop["owner_tg"], text, order_buttons(order))


# ---------------- subscription ----------------

async def show_sub(tg_id, shop):
    settings = {k: db.setting(k, v) for k, v in cfg.DEFAULT_SETTINGS.items()}
    plans = settings.get("plans") or {}
    text = f"💳 <b>الاشتراك</b>\n\n{shop_plan_text(shop)}\n"
    lines = ["", "الباقات المتاحة:"]
    for k, p in plans.items():
        lines.append(f"• <b>{tg.esc(p.get('name', k))}</b> — {p.get('price_yer', 0)} ريال شهرياً")
    lines.append("")
    lines.append(f"الدفع عبر محفظة جيب / ONE Cash: <code>{settings.get('wallet_number', '')}</code>")
    text += "\n".join(lines)
    rows = [[tg.btn(f"اشترك في الباقة {p.get('name', k)}", callback_data=f"sub:plan:{k}")] for k, p in plans.items()]
    rows.append([tg.btn("🏠 الرئيسية", callback_data="menu:home")])
    await tg.send_message(tg_id, text, tg.kb(rows))


async def sub_plan(tg_id, shop, plan_key):
    settings = {k: db.setting(k, v) for k, v in cfg.DEFAULT_SETTINGS.items()}
    plans = settings.get("plans") or {}
    if plan_key not in plans:
        return
    p = plans[plan_key]
    db.set_state(tg_id, "pay_ref", {"shop_id": shop["id"], "plan": plan_key})
    text = (f"💳 <b>اشتراك {tg.esc(p.get('name', plan_key))}</b> — {p.get('price_yer', 0)} ريال لمدة 30 يوماً\n\n"
            f"حوّل المبلغ إلى محفظة:\n<code>{settings.get('wallet_number', '')}</code>\n"
            f"({tg.esc(settings.get('wallet_name', ''))})\n\n"
            f"وبعد التحويل أرسل لي هنا رقم العملية أو آخر 4 أرقام من الحوالة.")
    await tg.send_message(tg_id, text)


async def pay_ref_step(tg_id, shop, text):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    plan_key = data.get("plan", "basic")
    ref = text.strip()
    if len(ref) < 3:
        await tg.send_message(tg_id, "أرسل رقم عملية التحويل (على الأقل 3 أرقام):")
        return
    settings = {k: db.setting(k, v) for k, v in cfg.DEFAULT_SETTINGS.items()}
    p = (settings.get("plans") or {}).get(plan_key, {})
    pay = db.ex("""INSERT INTO payments(shop_id,plan,amount,ref,status) VALUES(%s,%s,%s,%s,'pending') RETURNING *""",
                (shop["id"], plan_key, p.get("price_yer", 0), ref))
    db.clear_state(tg_id)
    await tg.send_message(tg_id, "✅ وصلنا طلب الاشتراك. يتم التحقق من التحويل وتفعيل الاشتراك قريباً.")
    if cfg.ADMIN_TG:
        text_admin = (f"💳 <b>طلب دفع جديد</b>\n"
                      f"المتجر: {tg.esc(shop['name'])} (<code>{shop['code']}</code>)\n"
                      f"الباقة: {tg.esc(p.get('name', plan_key))} — {p.get('price_yer', 0)} ريال\n"
                      f"رقم العملية: <code>{tg.esc(ref)}</code>\n"
                      f"المالك: <code>{shop['owner_tg']}</code>")
        markup = tg.kb([[tg.btn("✅ تأكيد", callback_data=f"pay:ok:{pay['id']}"), tg.btn("❌ رفض", callback_data=f"pay:no:{pay['id']}")]])
        await tg.send_message(cfg.ADMIN_TG, text_admin, markup)


async def decide_payment(cb, approve):
    tg_id = cb["from"]["id"]
    if tg_id != cfg.ADMIN_TG:
        await tg.answer_cb(cb["id"], "غير مصرح", True)
        return
    pid = int(cb["data"].split(":")[-1])
    pay = db.q1("SELECT * FROM payments WHERE id=%s", (pid,))
    if not pay:
        await tg.answer_cb(cb["id"], "غير موجود", True)
        return
    if pay["status"] != "pending":
        await tg.answer_cb(cb["id"], "تمت معالجته سابقاً", True)
        return
    shop = db.get_shop(pay["shop_id"])
    if not shop:
        return
    if approve:
        plan_key = pay["plan"]
        settings = {k: db.setting(k, v) for k, v in cfg.DEFAULT_SETTINGS.items()}
        p = (settings.get("plans") or {}).get(plan_key, {})
        now = now_utc()
        base = max(now, shop["plan_expires_at"] or now)
        new_exp = base + timedelta(days=30)
        max_products = int(p.get("max_products") or 0) if plan_key else shop["max_products"]
        db.ex("""UPDATE shops SET plan=%s, status='active', plan_expires_at=%s, max_products=%s WHERE id=%s""",
              (plan_key, new_exp, max_products, shop["id"]))
        db.ex("UPDATE payments SET status='approved', decided_at=now(), decided_by=%s WHERE id=%s", (tg_id, pid))
        await tg.edit_message(tg_id, cb["message"]["message_id"], (cb["message"].get("text") or "") + "\n\n✅ تم التأكيد وتفعيل الاشتراك.")
        if shop["owner_tg"]:
            await tg.send_message(shop["owner_tg"],
                                  f"🎉 تم تفعيل اشتراك <b>{tg.esc(p.get('name', plan_key))}</b> لمتجر <b>{tg.esc(shop['name'])}</b> لمدة 30 يوماً.\n"
                                  f"متجرك شغّال الآن ✅")
    else:
        db.ex("UPDATE payments SET status='rejected', decided_at=now(), decided_by=%s WHERE id=%s", (tg_id, pid))
        await tg.edit_message(tg_id, cb["message"]["message_id"], (cb["message"].get("text") or "") + "\n\n❌ تم الرفض.")
        if shop["owner_tg"]:
            await tg.send_message(shop["owner_tg"],
                                  "لم نتمكن من التحقق من التحويل. تأكد من رقم العملية أو تواصل معنا.")
    await tg.answer_cb(cb["id"], "تم")


# ---------------- settings ----------------

async def show_settings(tg_id, shop):
    text = (f"✏️ <b>إعدادات المحل</b>\n\n"
            f"الاسم: {tg.esc(shop['name'])}\n"
            f"النوع: {tg.esc(cfg.CATEGORIES.get(shop['category'], shop['category']))}\n"
            f"المدينة: {tg.esc(shop['city'])}\n"
            f"الهاتف: {tg.esc(shop['phone'])}\n"
            f"الحالة: {'مفتوح' if shop['status'] != 'paused' else 'موقوف مؤقتاً'}")
    toggle_txt = "⏸ إيقاف المتجر مؤقتاً" if shop["status"] != "paused" else "▶️ إعادة فتح المتجر"
    rows = [[tg.btn("✏️ تغيير الاسم", callback_data="set:name"), tg.btn("📞 تغيير الهاتف", callback_data="set:phone")],
            [tg.btn("📍 تغيير المدينة", callback_data="set:city")],
            [tg.btn("🎨 تخصيص المتجر (شعار، ألوان، تفضيلات)", callback_data="cust:home")],
            [tg.btn(toggle_txt, callback_data="set:toggle")],
            [tg.btn("🏠 الرئيسية", callback_data="menu:home")]]
    await tg.send_message(tg_id, text, tg.kb(rows))


async def settings_toggle(tg_id, shop):
    if shop["status"] == "paused":
        new_status = "trial" if shop["trial_ends_at"] and shop["trial_ends_at"] > now_utc() and shop["plan"] == "trial" else "active"
        if shop["plan"] == "trial" and not (shop["trial_ends_at"] and shop["trial_ends_at"] > now_utc()):
            new_status = "expired"
    else:
        new_status = "paused"
    db.ex("UPDATE shops SET status=%s WHERE id=%s", (new_status, shop["id"]))
    shop = db.get_shop(shop["id"])
    await tg.send_message(tg_id, "✅ تم فتح المتجر." if new_status != "paused" else "⏸️ تم إيقاف المتجر مؤقتاً. العملاء ما يقدروا يطلبوا الآن.")
    await show_settings(tg_id, shop)


async def settings_text_step(tg_id, text, field):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    shop = db.get_shop(data.get("shop_id")) or db.get_shop_by_owner(tg_id)
    if not shop:
        db.clear_state(tg_id)
        return
    val = text.strip()[:120]
    if field == "name":
        if len(val) < 2:
            await tg.send_message(tg_id, "الاسم قصير. اكتبه مرة ثانية:")
            return
        db.ex("UPDATE shops SET name=%s WHERE id=%s", (val, shop["id"]))
    elif field == "phone":
        val = val.replace(" ", "")
        if len(val) < 7:
            await tg.send_message(tg_id, "الرقم غير صحيح. اكتبه مرة ثانية:")
            return
        db.ex("UPDATE shops SET phone=%s WHERE id=%s", (val, shop["id"]))
    elif field == "city":
        db.ex("UPDATE shops SET city=%s WHERE id=%s", (val, shop["id"]))
    db.clear_state(tg_id)
    shop2 = db.get_shop(shop["id"])
    await tg.send_message(tg_id, "✅ تم التحديث.")
    await show_settings(tg_id, shop2)


# ---------------- customer storefront inside Telegram ----------------

def shop_logo_row(shop_id):
    return db.q1("SELECT data, mime FROM shop_logos WHERE shop_id=%s", (shop_id,))


def product_photo_arg(p):
    row = db.q1("SELECT data, mime FROM product_photos WHERE product_id=%s", (p["id"],))
    if row:
        return bytes(row["data"]), (row["mime"] or "image/jpeg")
    pf = p.get("photo_file_id") or ""
    if pf.startswith("static:"):
        return f"{cfg.APP_BASE}/static/{pf[7:]}", None
    return None, None


def active_products(shop_id):
    return db.q("SELECT * FROM products WHERE shop_id=%s AND active ORDER BY sort, id", (shop_id,))


def shop_categories(prods):
    cats = []
    for p in prods:
        c = (p.get("category") or "").strip()
        if c and c not in cats:
            cats.append(c)
    return cats


def get_cart(tg_id, shop_id):
    row = db.q1("SELECT items FROM carts WHERE tg_id=%s AND shop_id=%s", (tg_id, shop_id))
    items = (row["items"] if row else {}) or {}
    out = {}
    for k, v in items.items():
        try:
            q = int(v)
            if q > 0:
                out[int(k)] = min(99, q)
        except Exception:
            pass
    return out


def set_cart(tg_id, shop_id, cart):
    db.ex("""INSERT INTO carts(tg_id,shop_id,items,updated_at) VALUES(%s,%s,%s::jsonb,now())
             ON CONFLICT (tg_id,shop_id) DO UPDATE SET items=EXCLUDED.items, updated_at=now()""",
          (tg_id, shop_id, json.dumps({str(k): v for k, v in cart.items() if v > 0}, ensure_ascii=False)))


def cart_totals(shop, cart):
    prods = active_products(shop["id"])
    by = {p["id"]: p for p in prods}
    lines = []
    subtotal = 0.0
    for pid, q in cart.items():
        p = by.get(pid)
        if not p:
            continue
        lt = round(float(p["price"] or 0) * q, 2)
        subtotal += lt
        lines.append({"id": pid, "name": p["name"], "price": float(p["price"] or 0), "qty": q, "line_total": lt})
    meta = shop.get("meta") or {}
    fee = float(meta.get("delivery_fee") or 0) if lines else 0.0
    mino = float(meta.get("min_order") or 0)
    return lines, round(subtotal, 2), fee, round(subtotal + fee, 2), mino


def short(s, n=20):
    s = str(s or "")
    return s if len(s) <= n else s[:n - 1] + "…"


def _url_buttons(shop, p):
    row = []
    if p.get("whatsapp"):
        row.append(tg.btn("💬 واتساب", url=f"https://wa.me/{p['whatsapp']}"))
    if shop.get("phone") and p.get("show_call", True) is not False:
        row.append(tg.btn("📞 اتصال", url=f"tel:{shop['phone']}"))
    row.append(tg.btn("🌐 المتجر على الويب", url=store_url(shop)))
    return row


async def tg_shop_home(tg_id, shop):
    if not db.shop_open(shop):
        await tg.send_message(tg_id, f"⏸️ <b>{tg.esc(shop['name'])}</b>\nالمتجر متوقف مؤقتاً حالياً، حاول لاحقاً.")
        return
    p = logic.shop_prefs(shop)
    code = shop["code"]
    cat = cfg.CATEGORIES.get(shop["category"], shop["category"])
    lines = [f"🏪 <b>{tg.esc(shop['name'])}</b>"]
    meta = " · ".join([x for x in [cat, shop["city"]] if x])
    if meta:
        lines.append(tg.esc(meta))
    if p["tagline"]:
        lines.append(f"\n{tg.esc(p['tagline'])}")
    if p["announcement"]:
        lines.append(f"📢 {tg.esc(p['announcement'])}")
    if p["hours"]:
        lines.append(f"🕒 {tg.esc(p['hours'])}")
    prods = active_products(shop["id"])
    lines.append(f"\n🛍 {len(prods)} منتج — تصفح واطلب مباشرة من هنا 👇")
    cart = get_cart(tg_id, shop["id"])
    cc = sum(cart.values())
    rows = [[tg.btn("🛍 تصفح المنتجات", callback_data=f"s:list:{code}:0")]]
    cats = shop_categories(prods)
    if cats:
        crow = [tg.btn(f"🗂 {short(c, 16)}", callback_data=f"s:cat:{code}:{i}:0") for i, c in enumerate(cats[:6])]
        for i in range(0, len(crow), 2):
            rows.append(crow[i:i + 2])
    if cc:
        rows.append([tg.btn(f"🛒 السلة ({cc})", callback_data=f"s:cart:{code}")])
    rows.append(_url_buttons(shop, p))
    markup = tg.kb(rows)
    logo = shop_logo_row(shop["id"])
    if logo:
        res = await tg.send_photo(tg_id, bytes(logo["data"]), caption="\n".join(lines), reply_markup=markup, mime=logo["mime"] or "image/jpeg")
        if res and res.get("ok"):
            return
    await tg.send_message(tg_id, "\n".join(lines), markup)


async def tg_products_list(tg_id, shop, page=0, cat_idx=None):
    code = shop["code"]
    prods = active_products(shop["id"])
    cats = shop_categories(prods)
    title = f"🛍 <b>منتجات {tg.esc(shop['name'])}</b>"
    if cat_idx is not None and 0 <= cat_idx < len(cats):
        prods = [x for x in prods if (x.get("category") or "").strip() == cats[cat_idx]]
        title += f"\n🗂 {tg.esc(cats[cat_idx])}"
    if not prods:
        await tg.send_message(tg_id, "لا توجد منتجات في هذا القسم حالياً.",
                              tg.kb([[tg.btn("🔙 الرئيسية", callback_data=f"s:home:{code}")]]))
        return
    per = 6
    pages = max(1, (len(prods) + per - 1) // per)
    page = max(0, min(int(page or 0), pages - 1))
    chunk = prods[page * per:(page + 1) * per]
    rows = [[tg.btn(f"{p['name']} — {fmt_price(p['price'])} ريال", callback_data=f"s:prod:{code}:{p['id']}")] for p in chunk]
    if pages > 1:
        nav = []
        if cat_idx is not None:
            if page > 0:
                nav.append(tg.btn("⬅️ السابق", callback_data=f"s:cat:{code}:{cat_idx}:{page - 1}"))
            if page < pages - 1:
                nav.append(tg.btn("التالي ➡️", callback_data=f"s:cat:{code}:{cat_idx}:{page + 1}"))
        else:
            if page > 0:
                nav.append(tg.btn("⬅️ السابق", callback_data=f"s:list:{code}:{page - 1}"))
            if page < pages - 1:
                nav.append(tg.btn("التالي ➡️", callback_data=f"s:list:{code}:{page + 1}"))
        if nav:
            rows.append(nav)
    cart = get_cart(tg_id, shop["id"])
    cc = sum(cart.values())
    bottom = []
    if cc:
        bottom.append(tg.btn(f"🛒 السلة ({cc})", callback_data=f"s:cart:{code}"))
    bottom.append(tg.btn("🔙 الرئيسية", callback_data=f"s:home:{code}"))
    rows.append(bottom)
    title += f"\n{len(prods)} منتج" + (f" — صفحة {page + 1}/{pages}" if pages > 1 else "")
    await tg.send_message(tg_id, title, tg.kb(rows))


async def tg_product_card(tg_id, shop, pid):
    code = shop["code"]
    p = db.q1("SELECT * FROM products WHERE id=%s AND shop_id=%s AND active", (pid, shop["id"]))
    if not p:
        await tg.send_message(tg_id, "المنتج غير متوفر.", tg.kb([[tg.btn("🔙 المنتجات", callback_data=f"s:list:{code}:0")]]))
        return
    cart = get_cart(tg_id, shop["id"])
    qty = cart.get(p["id"], 0)
    cc = sum(cart.values())
    lines = [f"🛍 <b>{tg.esc(p['name'])}</b>"]
    if p["description"]:
        lines.append(tg.esc(p["description"]))
    lines.append(f"\n💰 <b>{fmt_price(p['price'])} ريال</b>")
    if qty:
        lines.append(f"في سلتك: {qty}")
    rows = []
    if qty > 0:
        rows.append([tg.btn(f"➕ أضف المزيد (في السلة {qty})", callback_data=f"s:add:{code}:{p['id']}")])
    else:
        rows.append([tg.btn("🛒 أضف إلى السلة", callback_data=f"s:add:{code}:{p['id']}")])
    if cc:
        rows.append([tg.btn(f"🧺 عرض السلة ({cc})", callback_data=f"s:cart:{code}")])
    back = f"s:list:{code}:0"
    pcat = (p.get("category") or "").strip()
    if pcat:
        cats_now = shop_categories(active_products(shop["id"]))
        if pcat in cats_now:
            back = f"s:cat:{code}:{cats_now.index(pcat)}:0"
    rows.append([tg.btn("🔙 رجوع للمنتجات", callback_data=back)])
    markup = tg.kb(rows)
    arg, mime = product_photo_arg(p)
    if arg:
        res = await tg.send_photo(tg_id, arg, caption="\n".join(lines), reply_markup=markup, mime=mime)
        if res and res.get("ok"):
            return
    await tg.send_message(tg_id, "\n".join(lines), markup)


async def tg_cart_screen(tg_id, shop):
    code = shop["code"]
    cart = get_cart(tg_id, shop["id"])
    lines_db, subtotal, fee, total, mino = cart_totals(shop, cart)
    if not lines_db:
        await tg.send_message(tg_id, "🛒 سلتك فاضية.\nتصفح منتجات المتجر وأضف ما يعجبك:",
                              tg.kb([[tg.btn("🛍 تصفح المنتجات", callback_data=f"s:list:{code}:0")],
                                     [tg.btn("🔙 الرئيسية", callback_data=f"s:home:{code}")]]))
        return
    text = [f"🛒 <b>سلة الطلبات — {tg.esc(shop['name'])}</b>", ""]
    rows = []
    for l in lines_db:
        text.append(f"• {l['qty']}× {tg.esc(l['name'])} — {fmt_price(l['line_total'])} ريال")
        rows.append([tg.btn("➖", callback_data=f"s:cd:{code}:{l['id']}"),
                     tg.btn(f"{short(l['name'], 16)} ×{l['qty']}", callback_data=f"s:prod:{code}:{l['id']}"),
                     tg.btn("➕", callback_data=f"s:ci:{code}:{l['id']}")])
    text.append("")
    text.append(f"المجموع الفرعي: {fmt_price(subtotal)} ريال")
    if fee > 0:
        text.append(f"🚚 رسوم التوصيل: {fmt_price(fee)} ريال")
    text.append(f"<b>الإجمالي: {fmt_price(total)} ريال</b>")
    ok = True
    if mino and subtotal < mino:
        ok = False
        text.append(f"\n⚠️ الحد الأدنى للطلب {fmt_price(mino)} ريال. أضف منتجات أكثر.")
    if ok:
        rows.append([tg.btn("✅ إتمام الطلب", callback_data=f"s:checkout:{code}")])
    rows.append([tg.btn("🛍 متابعة التسوق", callback_data=f"s:list:{code}:0"), tg.btn("🗑 تفريغ السلة", callback_data=f"s:clear:{code}")])
    rows.append([tg.btn("🔙 الرئيسية", callback_data=f"s:home:{code}")])
    await tg.send_message(tg_id, "\n".join(text), tg.kb(rows))


async def tg_confirm_screen(tg_id, shop, data):
    code = shop["code"]
    cart = get_cart(tg_id, shop["id"])
    lines_db, subtotal, fee, total, mino = cart_totals(shop, cart)
    if not lines_db:
        await tg.send_message(tg_id, "سلتك فاضية.", tg.kb([[tg.btn("🛍 تصفح المنتجات", callback_data=f"s:list:{code}:0")]]))
        return
    text = [f"🧾 <b>تأكيد الطلب — {tg.esc(shop['name'])}</b>", "",
            f"👤 {tg.esc(data.get('name', ''))}", f"📞 {tg.esc(data.get('phone', ''))}"]
    if data.get("address"):
        text.append(f"📍 {tg.esc(data['address'])}")
    if data.get("note"):
        text.append(f"📝 {tg.esc(data['note'])}")
    text.append("— — —")
    for l in lines_db:
        text.append(f"• {l['qty']}× {tg.esc(l['name'])} — {fmt_price(l['line_total'])} ريال")
    if fee > 0:
        text.append(f"🚚 رسوم التوصيل: {fmt_price(fee)} ريال")
    text.append(f"<b>الإجمالي: {fmt_price(total)} ريال</b>")
    rows = [[tg.btn("✅ تأكيد الطلب", callback_data=f"s:confirm:{code}")],
            [tg.btn("✏️ تعديل العنوان", callback_data=f"s:edit:{code}"), tg.btn("❌ إلغاء", callback_data=f"s:cancel:{code}")]]
    await tg.send_message(tg_id, "\n".join(text), tg.kb(rows))


async def buy_step(tg_id, msg, step):
    st = db.get_state(tg_id)
    data = dict((st["data"] if st else {}) or {})
    shop = db.get_shop(data.get("shop_id"))
    if not shop:
        db.clear_state(tg_id)
        return
    text = (msg.get("text") or "").strip()
    skip = ("تخطي", "تخطى", "skip", "-")
    if step == "name":
        if len(text) < 2:
            await tg.send_message(tg_id, "اكتب اسمك من فضلك:")
            return
        data["name"] = text[:80]
        data["step"] = "phone"
        db.set_state(tg_id, "buy_phone", data)
        await tg.send_message(tg_id, "📞 اكتب رقم جوالك:")
        return
    if step == "phone":
        digits = "".join(ch for ch in text if ch.isdigit())
        if len(digits) < 7:
            await tg.send_message(tg_id, "اكتب رقم جوال صحيح:")
            return
        data["phone"] = text[:30]
        data["step"] = "address"
        db.set_state(tg_id, "buy_address", data)
        await tg.send_message(tg_id, "📍 اكتب عنوانك / الحي (أو أرسل «تخطي»):")
        return
    if step == "address":
        data["address"] = "" if text in skip else text[:300]
        data["step"] = "note"
        db.set_state(tg_id, "buy_note", data)
        await tg.send_message(tg_id, "📝 أي ملاحظات على الطلب؟ (أو أرسل «تخطي»):")
        return
    if step == "note":
        data["note"] = "" if text in skip else text[:300]
        data["step"] = "confirm"
        db.set_state(tg_id, "buy_confirm", data)
        await tg_confirm_screen(tg_id, shop, data)
        return


async def handle_store_cb(cb, data):
    tg_id = cb["from"]["id"]
    mid = (cb.get("message") or {}).get("message_id")
    parts = data.split(":")
    act = parts[1] if len(parts) > 1 else ""
    code = parts[2] if len(parts) > 2 else ""
    shop = db.get_shop_by_code(code)

    async def ack(t="", alert=False):
        await tg.answer_cb(cb["id"], t, alert)

    async def fresh():
        if mid:
            try:
                await tg.delete_message(tg_id, mid)
            except Exception:
                pass

    if not shop:
        await ack("المتجر غير موجود")
        return
    if act == "home":
        await ack()
        await fresh()
        await tg_shop_home(tg_id, shop)
        return
    if not db.shop_open(shop):
        await ack("المتجر متوقف مؤقتاً حالياً", alert=True)
        return
    sid = shop["id"]
    try:
        if act == "list":
            page = int(parts[3]) if len(parts) > 3 else 0
            await ack()
            await fresh()
            await tg_products_list(tg_id, shop, page)
            return
        if act == "cat":
            idx = int(parts[3]) if len(parts) > 3 else 0
            page = int(parts[4]) if len(parts) > 4 else 0
            await ack()
            await fresh()
            await tg_products_list(tg_id, shop, page, idx)
            return
        if act == "prod":
            pid = int(parts[3])
            await ack()
            await fresh()
            await tg_product_card(tg_id, shop, pid)
            return
        if act == "add":
            pid = int(parts[3])
            p = db.q1("SELECT id FROM products WHERE id=%s AND shop_id=%s AND active", (pid, sid))
            if not p:
                await ack("المنتج غير متوفر", alert=True)
                return
            cart = get_cart(tg_id, sid)
            cart[pid] = min(99, cart.get(pid, 0) + 1)
            set_cart(tg_id, sid, cart)
            await ack("أُضيف إلى السلة ✅")
            await fresh()
            await tg_product_card(tg_id, shop, pid)
            return
        if act in ("ci", "cd"):
            pid = int(parts[3])
            cart = get_cart(tg_id, sid)
            if act == "ci":
                cart[pid] = min(99, cart.get(pid, 0) + 1)
            else:
                cart[pid] = cart.get(pid, 0) - 1
                if cart[pid] <= 0:
                    cart.pop(pid, None)
            set_cart(tg_id, sid, cart)
            await ack("تم")
            await fresh()
            await tg_cart_screen(tg_id, shop)
            return
        if act == "clear":
            set_cart(tg_id, sid, {})
            await ack("تم تفريغ السلة")
            await fresh()
            await tg_cart_screen(tg_id, shop)
            return
        if act == "cart":
            await ack()
            await fresh()
            await tg_cart_screen(tg_id, shop)
            return
        if act == "checkout":
            cart = get_cart(tg_id, sid)
            lines_db, subtotal, fee, total, mino = cart_totals(shop, cart)
            if not lines_db:
                await ack("السلة فاضية", alert=True)
                return
            if mino and subtotal < mino:
                await ack(f"الحد الأدنى للطلب {fmt_price(mino)} ريال", alert=True)
                return
            db.set_state(tg_id, "buy_name", {"shop_id": sid, "code": code, "step": "name"})
            await ack()
            await fresh()
            await tg.send_message(tg_id, "✍️ اكتب اسمك:")
            return
        if act == "edit":
            st = db.get_state(tg_id)
            sd = dict((st["data"] if st else {}) or {})
            if sd.get("shop_id") != sid:
                await ack("انتهت الجلسة، ابدأ الطلب من جديد", alert=True)
                return
            sd["step"] = "address"
            db.set_state(tg_id, "buy_address", sd)
            await ack()
            await fresh()
            await tg.send_message(tg_id, "📍 اكتب عنوانك / الحي (أو أرسل «تخطي»):")
            return
        if act == "cancel":
            db.clear_state(tg_id)
            await ack("تم الإلغاء")
            await fresh()
            await tg_cart_screen(tg_id, shop)
            return
        if act == "confirm":
            st = db.get_state(tg_id)
            sd = dict((st["data"] if st else {}) or {})
            if not sd or sd.get("shop_id") != sid or sd.get("step") != "confirm" or not sd.get("phone"):
                await ack("انتهت الجلسة، ابدأ الطلب من جديد", alert=True)
                return
            cart = get_cart(tg_id, sid)
            payload = {"name": sd.get("name", ""), "phone": sd.get("phone", ""),
                       "address": sd.get("address", ""), "note": sd.get("note", ""),
                       "items": [{"id": pid, "qty": q} for pid, q in cart.items()]}
            order, err = logic.create_order(shop, payload)
            if err:
                await ack(err, alert=True)
                return
            set_cart(tg_id, sid, {})
            db.clear_state(tg_id)
            try:
                await notify_owner_new_order(shop, order)
            except Exception:
                log.exception("notify owner failed")
            await ack("تم إرسال طلبك ✅")
            await fresh()
            msg = (f"✅ <b>تم إرسال طلبك!</b>\n\n"
                   f"رقم الطلب: <code>{order['code']}</code>\n"
                   f"الإجمالي: <b>{fmt_price(order['total'])} ريال</b>\n"
                   f"الحالة: {cfg.ORDER_STATUS.get(order['status'], order['status'])}\n\n"
                   f"المحل وصله طلبك وراح يتواصل معك.")
            await tg.send_message(tg_id, msg, tg.kb([
                [tg.btn("🔄 تحديث حالة الطلب", callback_data=f"s:track:{code}:{order['code']}")],
                [tg.btn("🛍 متابعة التسوق", callback_data=f"s:home:{code}")]]))
            return
        if act == "track":
            ocode = parts[3] if len(parts) > 3 else ""
            o = db.q1("SELECT * FROM orders WHERE code=%s AND shop_id=%s", (ocode, sid))
            await ack()
            await fresh()
            if not o:
                await tg.send_message(tg_id, "الطلب غير موجود.", tg.kb([[tg.btn("🔙 المتجر", callback_data=f"s:home:{code}")]]))
                return
            stats = {"new": "🕒 جديد — بانتظار تأكيد المحل", "processing": "⏳ قيد التجهيز",
                     "delivered": "✅ تم التسليم", "cancelled": "❌ ملغي"}
            text = (f"🧾 <b>طلب {o['code']}</b>\n"
                    f"الحالة: {stats.get(o['status'], cfg.ORDER_STATUS.get(o['status'], o['status']))}\n"
                    f"الإجمالي: <b>{fmt_price(o['total'])} ريال</b>\n"
                    f"من: {tg.esc(shop['name'])}")
            await tg.send_message(tg_id, text, tg.kb([
                [tg.btn("🔄 تحديث الحالة", callback_data=f"s:track:{code}:{o['code']}")],
                [tg.btn("🔙 المتجر", callback_data=f"s:home:{code}")]]))
            return
        await ack()
    except Exception:
        log.exception("store callback failed: %s", data)
        try:
            await ack("صار خطأ، جرب مرة ثانية")
        except Exception:
            pass


# ---------------- customization ----------------

CUST_PROMPTS = {
    "tagline": ("✍️ اكتب وصفاً قصيراً يظهر تحت اسم متجرك (أو أرسل «حذف»):", 120),
    "announce": ("📢 اكتب نص شريط الإعلان الذي يظهر أعلى المتجر، مثل: توصيل مجاني داخل صنعاء (أو «حذف»):", 160),
    "hours": ("🕒 اكتب ساعات العمل، مثل: يومياً 8 صباحاً - 10 مساءً (أو «حذف»):", 80),
    "wa": ("💬 اكتب رقم واتساب المتجر مثل 9677xxxxxxxx (أو «حذف»):", 20),
    "fee": ("🚚 اكتب رسوم التوصيل بالريال (0 = توصيل مجاني):", 12),
    "min": ("💰 اكتب الحد الأدنى لقيمة الطلب بالريال (0 = بدون حد أدنى):", 12),
    "paynote": ("📝 اكتب ملاحظة الدفع/الطلب التي تظهر أسفل نموذج الطلب (أو «حذف» للافتراضية):", 160),
}

CUST_FIELDS = {"tagline": "tagline", "announce": "announcement", "hours": "hours", "wa": "whatsapp",
               "fee": "delivery_fee", "min": "min_order", "paynote": "pay_note",
               "primary": "primary", "accent": "accent"}


def save_meta(shop_id, **kv):
    shop = db.get_shop(shop_id)
    meta = dict((shop or {}).get("meta") or {})
    for k, v in kv.items():
        if v is None:
            meta.pop(k, None)
        else:
            meta[k] = v
    db.ex("UPDATE shops SET meta=%s::jsonb WHERE id=%s", (json.dumps(meta, ensure_ascii=False), shop_id))


def cust_screen(shop):
    p = logic.shop_prefs(shop)
    th = p["theme"]
    def yn(b):
        return "✅" if b else "⛔"
    if p["custom_primary"] or p["custom_accent"]:
        color_txt = f"مخصص ({th['primary']} / {th['accent']})"
    else:
        color_txt = th["name"]
    lines = [
        f"🎨 <b>تخصيص المتجر</b> — {tg.esc(shop['name'])}",
        "خصّص متجرك على ذوقك: الشعار، الألوان، وكل التفاصيل.",
        "",
        f"🖼 الشعار: {'مرفوع ✅' if p['logo'] else 'غير مرفوع'}",
        f"🎨 اللون: {tg.esc(color_txt)}",
        f"✍️ الوصف: {tg.esc(p['tagline']) if p['tagline'] else '—'}",
        f"📢 شريط الإعلان: {tg.esc(p['announcement']) if p['announcement'] else '—'}",
        f"🕒 ساعات العمل: {tg.esc(p['hours']) if p['hours'] else '—'}",
        f"💬 واتساب: {tg.esc(p['whatsapp']) if p['whatsapp'] else '—'}",
        (f"🚚 رسوم التوصيل: {fmt_price(p['delivery_fee'])} ريال" if p["delivery_fee"] > 0 else "🚚 رسوم التوصيل: مجاني"),
        (f"💰 الحد الأدنى للطلب: {fmt_price(p['min_order'])} ريال" if p["min_order"] > 0 else "💰 الحد الأدنى للطلب: بدون"),
        f"📝 ملاحظة الدفع: {tg.esc(p['pay_note']) if p['pay_note'] else 'الافتراضية'}",
        "",
        f"🔍 البحث: {yn(p['show_search'])}   🗂 الأقسام: {yn(p['show_categories'])}   📞 الاتصال: {yn(p['show_call'])}",
    ]
    logo_row = [tg.btn("🖼 تغيير الشعار", callback_data="cust:logo")]
    if p["logo"]:
        logo_row.append(tg.btn("🗑 حذف الشعار", callback_data="cust:logodel"))
    rows = [
        logo_row,
        [tg.btn("🎨 ألوان المتجر", callback_data="cust:themes")],
        [tg.btn("✍️ الوصف", callback_data="cust:tagline"), tg.btn("📢 شريط الإعلان", callback_data="cust:announce")],
        [tg.btn("🕒 ساعات العمل", callback_data="cust:hours"), tg.btn("💬 رقم واتساب", callback_data="cust:wa")],
        [tg.btn("🚚 رسوم التوصيل", callback_data="cust:fee"), tg.btn("💰 الحد الأدنى", callback_data="cust:min")],
        [tg.btn("📝 ملاحظة الدفع", callback_data="cust:paynote")],
        [tg.btn("🔍 البحث " + yn(p["show_search"]), callback_data="cust:tg:show_search"),
         tg.btn("🗂 الأقسام " + yn(p["show_categories"]), callback_data="cust:tg:show_categories"),
         tg.btn("📞 الاتصال " + yn(p["show_call"]), callback_data="cust:tg:show_call")],
        [tg.btn("♻️ استعادة الافتراضي", callback_data="cust:reset"), tg.btn("🏠 الرئيسية", callback_data="menu:home")],
    ]
    return "\n".join(lines), tg.kb(rows)


async def show_cust(tg_id, shop, mid=None):
    text, markup = cust_screen(shop)
    if mid:
        await tg.edit_message(tg_id, mid, text, markup)
    else:
        await tg.send_message(tg_id, text, markup)


def cust_themes_screen(shop):
    meta = shop.get("meta") or {}
    cur = meta.get("theme") if meta.get("theme") in cfg.THEMES else "royal"
    custom = logic.valid_hex(meta.get("primary")) or logic.valid_hex(meta.get("accent"))
    text = ("🎨 <b>ألوان المتجر</b>\n\nاختر الطقم اللي يعجبك، وراح يتغير لون المتجر كامل:"
            " العناوين، الأزرار، السلة والشريط.\n\nأو اختر «ألوان مخصصة» وتكتب كود اللون بنفسك.")
    rows = []
    for k, v in cfg.THEMES.items():
        mark = "✅ " if (k == cur and not custom) else ""
        rows.append([tg.btn(f"{mark}{v['name']}", callback_data=f"cust:theme:{k}")])
    rows.append([tg.btn("✏️ ألوان مخصصة", callback_data="cust:custom")])
    rows.append([tg.btn("↩️ رجوع", callback_data="cust:home")])
    return text, tg.kb(rows)


async def cust_text_step(tg_id, msg, field):
    st = db.get_state(tg_id)
    data = (st["data"] if st else {}) or {}
    shop = db.get_shop(data.get("shop_id")) or db.get_shop_by_owner(tg_id)
    if not shop:
        db.clear_state(tg_id)
        return
    text = (msg.get("text") or "").strip()
    photo = msg.get("photo")
    clear_words = ("حذف", "تخطي", "تخطى", "الافتراضي", "افتراضي", "-", "skip")

    if field == "logo":
        if photo:
            file_id = photo[-1]["file_id"]
            ok = await logic.save_shop_logo(shop["id"], file_id)
            db.clear_state(tg_id)
            if not ok:
                await tg.send_message(tg_id, "ما قدرنا نحفظ الصورة. جرّب صورة ثانية أصغر.")
                return
            await tg.send_message(tg_id, "✅ تم رفع شعار المتجر. شوف متجرك 👇", tg.kb([[tg.btn("📱 فتح المتجر", url=store_url(shop))], [tg.btn("↩️ تخصيص المتجر", callback_data="cust:home")]]))
        elif text in clear_words:
            logic.delete_shop_logo(shop["id"])
            db.clear_state(tg_id)
            await tg.send_message(tg_id, "🗑 تم حذف الشعار.")
            await show_cust(tg_id, db.get_shop(shop["id"]))
        else:
            await tg.send_message(tg_id, "📷 أرسل صورة الشعار (أو أرسل «حذف» لإزالته):")
        return

    if field in ("primary", "accent"):
        label = "اللون الأساسي" if field == "primary" else "اللون الثانوي"
        if text in clear_words:
            save_meta(shop["id"], **{field: None})
            db.clear_state(tg_id)
            await tg.send_message(tg_id, f"✅ رجع {label} للون الطقم.")
            await show_cust(tg_id, db.get_shop(shop["id"]))
            return
        v = text.strip()
        if not v.startswith("#"):
            v = "#" + v
        if not logic.valid_hex(v):
            await tg.send_message(tg_id, "اكتب كود اللون بصيغة #RRGGBB مثل #0f766e:")
            return
        lum = logic.hex_lum(v)
        if field == "primary" and lum > 0.30:
            await tg.send_message(tg_id, "اللون فاتح وما يبان جيداً على الأزرار. اختر لون أغمق مثل #0f766e أو #1e3a8a:")
            return
        if field == "accent" and lum > 0.78:
            await tg.send_message(tg_id, "اللون فاتح جداً وما يبان على الخلفية البيضاء. اختر لون أوضح:")
            return
        save_meta(shop["id"], **{field: v.lower()})
        db.clear_state(tg_id)
        await tg.send_message(tg_id, f"✅ تم حفظ {label}. شوف متجرك 👇", tg.kb([[tg.btn("📱 فتح المتجر", url=store_url(shop))], [tg.btn("↩️ تخصيص المتجر", callback_data="cust:home")]]))
        return

    key = CUST_FIELDS.get(field)
    if not key:
        db.clear_state(tg_id)
        return
    prompt, maxlen = CUST_PROMPTS.get(field, ("", 120))
    if field in ("fee", "min"):
        try:
            val = float(text.replace(",", "").replace("ريال", "").strip() or "0")
        except Exception:
            await tg.send_message(tg_id, "اكتب رقماً صحيحاً (مثال: 1000 أو 0):")
            return
        if val < 0 or val > 10000000:
            await tg.send_message(tg_id, "الرقم كبير جداً. اكتب مبلغاً معقولاً:")
            return
        val = int(val) if val == int(val) else round(val, 2)
        save_meta(shop["id"], **{key: val})
        db.clear_state(tg_id)
        await tg.send_message(tg_id, "✅ تم الحفظ.")
        await show_cust(tg_id, db.get_shop(shop["id"]))
        return
    if field == "wa":
        if text in clear_words:
            save_meta(shop["id"], whatsapp=None)
            db.clear_state(tg_id)
            await tg.send_message(tg_id, "✅ تم حذف رقم الواتساب.")
            await show_cust(tg_id, db.get_shop(shop["id"]))
            return
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits.startswith("00"):
            digits = digits[2:]
        if digits.startswith("0"):
            digits = digits[1:]
        if digits.startswith("7") and len(digits) == 9:
            digits = "967" + digits
        if digits.startswith("9677") and len(digits) == 12:
            pass
        elif len(digits) < 10 or len(digits) > 15:
            await tg.send_message(tg_id, "الرقم غير صحيح. اكتبه مثل 967773201030 أو 0773201030:")
            return
        save_meta(shop["id"], whatsapp=digits)
        db.clear_state(tg_id)
        await tg.send_message(tg_id, "✅ تم حفظ رقم الواتساب.")
        await sh