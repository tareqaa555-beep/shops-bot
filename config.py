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
BOT_USERNAME = env("BOT_USERNAME", "").lstrip("@")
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

CATEGORIES = {
    "grocery": "بقالة ومواد غذائية",
    "restaurant": "مطعم / كافيه",
    "clothes": "ملابس وأزياء",
    "electronics": "جوالات وإلكترونيات",
    "home": "مستلزمات منزلية",
    "other": "أخرى",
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
