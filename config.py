import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_env_file(p: Path):
    try:
        for raw in p.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except FileNotFoundError:
        pass


_load_env_file(BASE_DIR / ".env")


def env(k, default=""):
    return os.environ.get(k, default)


BOT_TOKEN = env("BOT_TOKEN")
BOT_USERNAME = env("BOT_USERNAME", "Matjareyemen_bot").lstrip("@")
ADMIN_TG = int(env("ADMIN_TG", "980014796") or 0)
DATABASE_URL = env("DATABASE_URL")
ADMIN_PASSWORD = env("ADMIN_PASSWORD", "shops-admin-2026")
SECRET_KEY = env("SECRET_KEY", "shops-secret-2026")
CRON_KEY = env("CRON_KEY", "shops-cron-2026")
WEBHOOK_BASE = env("WEBHOOK_BASE", "").rstrip("/")
WEBHOOK_SECRET = env("WEBHOOK_SECRET", "sh-hook-2026")
MODE = env("MODE", "webhook" if WEBHOOK_BASE else "polling")
PORT = int(env("PORT", "8000"))
TG_DRY = env("TG_DRY", "0") == "1"
APP_BASE = env("APP_BASE", WEBHOOK_BASE).rstrip("/")
GEMINI_API_KEY = env("GEMINI_API_KEY")
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-2.5-flash")

CATEGORIES = {
    "grocery": "بقالة ومواد غذائية",
    "restaurant": "مطعم / كافيه",
    "clothes": "ملابس وأزياء",
    "electronics": "جوالات وإلكترونيات",
    "home": "مستلزمات منزلية",
    "other": "أخرى",
}

# أقسام مقترحة حسب نوع نشاط المتجر (يقدر صاحب المتجر يضيفها بضغطة أو ينشئ غيرها)
SUGGESTED_CATS = {
    "grocery": ["مواد غذائية", "مشروبات", "منظفات", "معلبات", "بهارات", "حلويات"],
    "restaurant": ["وجبات", "مشروبات", "حلويات", "إفطار", "عصائر"],
    "clothes": ["رجالي", "نسائي", "أطفال", "أحذية", "عطور", "إكسسوارات"],
    "electronics": ["جوالات", "إكسسوارات", "شواحن", "سماعات", "ساعات"],
    "home": ["أدوات مطبخ", "أثاث", "ديكور", "مفروشات", "تنظيف"],
    "other": ["جديد", "عروض", "الأكثر مبيعاً"],
}

CITIES = ["صنعاء", "عدن", "تعز", "الحديدة", "إب", "حضرموت", "أخرى"]

ORDER_STATUS = {
    "new": "جديد",
    "processing": "قيد التجهيز",
    "delivered": "تم التسليم",
    "cancelled": "ملغي",
}

SHOP_STATUS = {
    "trial": "تجربة مجانية",
    "active": "اشتراك فعّال",
    "expired": "منتهي",
    "paused": "موقوف مؤقتاً",
}

REFERRAL_BONUS = 50

THEMES = {
    "royal": {"name": "ملكي — كحلي وذهبي", "primary": "#0f1b2d", "accent": "#c8962e", "bg": "#f5f6f8"},
    "emerald": {"name": "زمردي — أخضر وذهبي", "primary": "#0f3d2e", "accent": "#c9a227", "bg": "#f4f7f5"},
    "rose": {"name": "وردي — عنابي ووردي", "primary": "#4a1a2c", "accent": "#d4698a", "bg": "#fbf5f7"},
    "sky": {"name": "بحري — أزرق وفيروزي", "primary": "#0d2c47", "accent": "#1fa2c4", "bg": "#f3f8fb"},
    "coffee": {"name": "قهوة — بني وذهبي", "primary": "#3a2416", "accent": "#c8873f", "bg": "#faf6f1"},
    "violet": {"name": "بنفسجي — بنفسجي وذهبي", "primary": "#2e1a47", "accent": "#b98a2e", "bg": "#f7f4fb"},
    "crimson": {"name": "أحمر — أحمر داكن وذهبي", "primary": "#3b0d0d", "accent": "#d4a537", "bg": "#f8f4f4"},
    "mono": {"name": "أسود — أسود وفضي", "primary": "#18181b", "accent": "#d4d4d8", "bg": "#f4f4f5"},
}

# مفاتيح تخصيص المتجر المحفوظة في shops.meta
CUSTOM_KEYS = ["tagline", "announcement", "theme", "primary", "accent",
               "show_search", "show_categories", "show_call", "whatsapp",
               "delivery_fee", "min_order", "pay_note", "hours"]

DEFAULT_SETTINGS = {
    "plans": {
        "basic": {"name": "الأساسية", "price_yer": 5000, "max_products": 100},
        "pro": {"name": "المتقدمة", "price_yer": 10000, "max_products": 0},
    },
    "trial_days": 14,
    "trial_max_products": 30,
    "wallet_number": "773201030",
    "wallet_name": "جيب / ONE Cash — 773201030",
    "brand": "بوت المتاجر اليمنية — من Creative Media",
}
