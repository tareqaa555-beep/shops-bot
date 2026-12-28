"""مساعد الذكاء الاصطناعي لمتجري: أوصاف المنتجات، قراءة الصور، الاستيراد، المنشورات، رد العملاء، التقارير."""
import base64
import json
import logging
import re

import httpx

import config as cfg

log = logging.getLogger("shops.ai")

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def available():
    return bool(cfg.GEMINI_API_KEY)


def _extract_text(j):
    try:
        parts = j["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip()
    except Exception:
        return ""


async def generate(prompt, system=None, image=None, mime="image/jpeg", json_mode=False, temperature=0.7, timeout=60):
    """One Gemini call. Returns text or None on failure."""
    if not available():
        return None
    parts = []
    if image:
        parts.append({"inlineData": {"mimeType": mime or "image/jpeg", "data": base64.b64encode(image).decode()}})
    parts.append({"text": prompt})
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    model = cfg.GEMINI_MODEL or "gemini-2.5-flash"
    last_err = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(API_URL.format(model=model),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": cfg.GEMINI_API_KEY},
                                 json=body)
            if r.status_code == 200:
                return _extract_text(r.json()) or None
            log.warning("gemini %s: %s", r.status_code, r.text[:300])
            if r.status_code not in (429, 500, 502, 503, 504):
                return None
            last_err = f"status {r.status_code}"
        except Exception as e:
            log.warning("gemini call failed (attempt %s): %s", attempt + 1, str(e)[:120])
            last_err = str(e)[:120]
        if attempt == 0:
            import asyncio
            await asyncio.sleep(1.5)
    log.warning("gemini gave up: %s", last_err)
    return None


def _parse_json(txt):
    if not txt:
        return None
    t = txt.strip()
    t = re.sub(r"^```(json)?", "", t).strip().strip("```").strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    m = re.search(r"[\{\[].*[\}\]]", t, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            return None
    return None


async def product_description(name, shop_name="", category="", price=None, image=None, mime="image/jpeg"):
    sys = ("أنت كاتب محتوى تسويقي يمني. تكتب أوصاف منتجات عربية قصيرة وجذابة للطلبات عبر الإنترنت. "
           "لا تخترع مواصفات غير موجودة في الاسم أو الصورة. اكتب بلهجة فصحى بسيطة مفهومة للجميع، 2-3 أسطر، بلا مبالغات ولا أسعار إلا إذا ذُكرت.")
    prompt = f"اكتب وصفاً تسويقياً قصيراً (حتى 220 حرفاً) لهذا المنتج:\nالاسم: {name}\nالمتجر: {shop_name}\nالنوع: {category}\n"
    if price:
        prompt += f"السعر: {price} ريال\n"
    prompt += "أعد الوصف فقط بدون عناوين أو علامات."
    txt = await generate(prompt, system=sys, image=image, mime=mime)
    if not txt:
        return None
    return txt.strip().strip('"').strip()[:400]


async def read_product_image(image, mime="image/jpeg", shop_name="", category=""):
    """Read a product photo and suggest name, price (YER, may be null), description."""
    sys = ("أنت مساعد لمتاجر يمنية. تقرأ صورة منتج وتقترح بياناته. أجب بكائن JSON فقط بالمفاتيح: "
           "name (اسم قصير بالعربية)، price (رقم تقديري بالريال اليمني أو null إذا لا يمكن تقديره)، "
           "description (وصف تسويقي قصير بالعربية حتى 220 حرفاً). لا تضف أي نص خارج JSON.")
    prompt = f"اقرأ هذا المنتج من صورة وأعطني بياناته. اسم المتجر: {shop_name}\nنوع النشاط: {category}"
    txt = await generate(prompt, system=sys, image=image, mime=mime, json_mode=True, timeout=60)
    j = _parse_json(txt)
    if not isinstance(j, dict) or not j.get("name"):
        return None
    price = j.get("price")
    try:
        price = float(str(price).replace(",", "").replace("ريال", "").strip()) if price not in (None, "", "null") else None
        if price is not None and price <= 0:
            price = None
    except Exception:
        price = None
    return {"name": str(j.get("name")).strip()[:80],
            "price": price,
            "description": str(j.get("description") or "").strip()[:400]}


async def parse_products_from_text(page_text, url=""):
    """Extract a list of products from raw page text. Returns list of dicts or None."""
    sys = ("أنت محلل صفحات متاجر إلكترونية. من نص الصفحة تستخرج المنتجات المعروضة. "
           "أجب بكائن JSON فقط: {\"products\": [{\"name\": \"...\", \"price\": رقم أو null, \"description\": \"وصف قصير أو فارغ\"}]}. "
           "لا تخترع منتجات غير موجودة. إذا لم تجد منتجات أعد {\"products\": []}. الحد الأقصى 12 منتجاً.")
    txt = await generate(f"الرابط: {url}\n\nنص الصفحة:\n{page_text[:7000]}", system=sys, json_mode=True, timeout=60)
    j = _parse_json(txt)
    if not isinstance(j, dict):
        return None
    out = []
    for it in (j.get("products") or [])[:12]:
        if not isinstance(it, dict) or not it.get("name"):
            continue
        try:
            pr = it.get("price")
            pr = float(str(pr).replace(",", "").replace("ريال", "").strip()) if pr not in (None, "", "null") else 0
            if pr < 0:
                pr = 0
        except Exception:
            pr = 0
        out.append({"name": str(it.get("name")).strip()[:80], "price": round(pr, 2),
                    "description": str(it.get("description") or "").strip()[:400]})
    return out


async def ad_post(shop, product=None, offer_text=""):
    shops_name = shop.get("name") or ""
    phone = shop.get("phone") or ""
    link = ""
    try:
        if cfg.BOT_USERNAME:
            link = f"https://t.me/{cfg.BOT_USERNAME}?start=shop_{shop['code']}"
        else:
            link = f"{cfg.APP_BASE}/s/{shop['code']}"
    except Exception:
        link = ""
    sys = ("أنت كاتب منشورات إعلانية يمني محترف. تكتب منشوراً جاهزاً للنشر على واتساب وفيسبوك وتلغرام، "
           "بالعربية ولهجة يمنية خفيفة، مع إيموجي مناسبة، جذاب ومختصر (5-8 أسطر)، ويحتوي سعر المنتج ورقم التواصل والرابط إن وُجدت. "
           "لا تخترع خصومات أو مواصفات غير مذكورة. أعد نص المنشور فقط.")
    if product:
        prompt = (f"اكتب منشوراً إعلانياً لمنتج:\nالمتجر: {shops_name}\nالمنتج: {product['name']}\n"
                  f"السعر: {product.get('price', 0)} ريال\nالوصف: {product.get('description', '')}\n"
                  f"هاتف المتجر: {phone}\nرابط الطلب: {link}")
    else:
        prompt = (f"اكتب منشوراً إعلانياً لعرض/خصم في المتجر:\nالمتجر: {shops_name}\nالعرض: {offer_text}\n"
                  f"هاتف المتجر: {phone}\nرابط الطلب: {link}")
    txt = await generate(prompt, system=sys, timeout=45)
    return txt.strip() if txt else None


async def answer_customer(shop, products, question):
    """Answer a customer question using only the shop's catalog."""
    lines = []
    for p in products[:60]:
        d = (p.get("description") or "").strip().replace("\n", " ")
        lines.append(f"- {p['name']} — {p.get('price', 0)} ريال" + (f" — {d[:90]}" if d else ""))
    catalog = "\n".join(lines) or "(لا توجد منتجات)"
    sys = ("أنت «مساعد المتجر» داخل متجر إلكتروني يمني. تجيب على أسئلة العملاء بالعربية وبأسلوب ودود مختصر (سطر إلى ثلاثة أسطر). "
           "اعتمد فقط على قائمة المنتجات والأسعار المعطاة. لا تخترع منتجات أو أسعاراً أو خصومات أو مواعيد توصيل. "
           "إذا سأل عن منتج غير موجود قل له إنه غير متوفر حالياً واقترح بديلاً من القائمة إن وُجد. "
           "إذا سأل عن الطلب أو التوصيل أو الدفع ولم تكن المعلومة في القائمة، وجهه للتواصل مع صاحب المتجر. "
           "لا تكتب أكواداً ولا روابط إلا رابط المتجر إن طُلب. أعد الجواب فقط.")
    prompt = (f"المتجر: {shop.get('name', '')}\nهاتف المتجر: {shop.get('phone', '')}\n"
              f"المنتجات والأسعار:\n{catalog}\n\nسؤال العميل: {question}")
    txt = await generate(prompt, system=sys, temperature=0.4, timeout=45)
    return txt.strip() if txt else None


async def report_summary(shop_name, stats_text):
    sys = ("أنت مستشار تجارة إلكترونية يمني. تقرأ أرقام متجر وتكتب تقريراً قصيراً ومفيداً لصاحبه بالعربية "
           "(3-5 أسطر ملخص + حتى 3 توصيات عملية مرقمة). اعتمد على الأرقام فقط ولا تخترع أرقاماً. "
           "لكل توصية سبب من الأرقام. أعد التقرير فقط مع الإيموجي.")
    prompt = f"المتجر: {shop_name}\n\nأرقام آخر 30 يوماً:\n{stats_text}\n\nاكتب التقرير الذكي."
    txt = await generate(prompt, system=sys, temperature=0.5, timeout=45)
    return txt.strip() if txt else None
