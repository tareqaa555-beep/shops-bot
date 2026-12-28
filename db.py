import json
import logging
import secrets
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

import config as cfg

log = logging.getLogger("shops.db")

_pool = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value JSONB NOT NULL);
CREATE TABLE IF NOT EXISTS shops (
  id BIGSERIAL PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  category TEXT DEFAULT 'other',
  city TEXT DEFAULT '',
  phone TEXT DEFAULT '',
  owner_tg BIGINT,
  owner_name TEXT DEFAULT '',
  plan TEXT DEFAULT 'trial',
  status TEXT DEFAULT 'trial',
  trial_ends_at TIMESTAMPTZ,
  plan_expires_at TIMESTAMPTZ,
  max_products INT DEFAULT 30,
  meta JSONB DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_shops_owner ON shops(owner_tg);
CREATE TABLE IF NOT EXISTS products (
  id BIGSERIAL PRIMARY KEY,
  shop_id BIGINT REFERENCES shops(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  price NUMERIC(12,2) DEFAULT 0,
  description TEXT DEFAULT '',
  category TEXT DEFAULT '',
  photo_file_id TEXT DEFAULT '',
  active BOOLEAN DEFAULT TRUE,
  sort INT DEFAULT 0,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_products_shop ON products(shop_id);
CREATE TABLE IF NOT EXISTS shop_logos (
  shop_id BIGINT PRIMARY KEY REFERENCES shops(id) ON DELETE CASCADE,
  mime TEXT DEFAULT 'image/jpeg',
  data BYTEA NOT NULL,
  updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE IF NOT EXISTS product_photos (
  product_id BIGINT PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
  mime TEXT DEFAULT 'image/jpeg',
  data BYTEA NOT NULL,
  updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE IF NOT EXISTS orders (
  id BIGSERIAL PRIMARY KEY,
  shop_id BIGINT REFERENCES shops(id) ON DELETE CASCADE,
  code TEXT UNIQUE NOT NULL,
  customer_name TEXT DEFAULT '',
  customer_phone TEXT DEFAULT '',
  address TEXT DEFAULT '',
  note TEXT DEFAULT '',
  total NUMERIC(12,2) DEFAULT 0,
  items JSONB DEFAULT '[]'::jsonb,
  status TEXT DEFAULT 'new',
  log JSONB DEFAULT '[]'::jsonb,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_orders_shop ON orders(shop_id);
CREATE TABLE IF NOT EXISTS payments (
  id BIGSERIAL PRIMARY KEY,
  shop_id BIGINT REFERENCES shops(id) ON DELETE CASCADE,
  plan TEXT NOT NULL,
  amount NUMERIC(12,2) DEFAULT 0,
  ref TEXT DEFAULT '',
  status TEXT DEFAULT 'pending',
  created_at TIMESTAMPTZ DEFAULT now(),
  decided_at TIMESTAMPTZ,
  decided_by BIGINT
);
CREATE TABLE IF NOT EXISTS carts (
  tg_id BIGINT NOT NULL,
  shop_id BIGINT NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
  items JSONB NOT NULL DEFAULT '{}'::jsonb,
  updated_at TIMESTAMPTZ DEFAULT now(),
  PRIMARY KEY (tg_id, shop_id)
);
CREATE TABLE IF NOT EXISTS bot_state (
  tg_id BIGINT PRIMARY KEY,
  state TEXT DEFAULT '',
  data JSONB DEFAULT '{}'::jsonb,
  updated_at TIMESTAMPTZ DEFAULT now()
);
ALTER TABLE shops ADD COLUMN IF NOT EXISTS points INT DEFAULT 0;
ALTER TABLE shops ADD COLUMN IF NOT EXISTS referred_by BIGINT;
CREATE TABLE IF NOT EXISTS referrals (
  id BIGSERIAL PRIMARY KEY,
  referrer_shop BIGINT NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
  referred_shop BIGINT UNIQUE NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
  bonus INT DEFAULT 0,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_referrals_referrer ON referrals(referrer_shop);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS customer_tg BIGINT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS coupon_code TEXT DEFAULT '';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS discount NUMERIC(12,2) DEFAULT 0;
CREATE TABLE IF NOT EXISTS coupons (
  id BIGSERIAL PRIMARY KEY,
  shop_id BIGINT NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
  code TEXT NOT NULL,
  kind TEXT DEFAULT 'pct',
  value NUMERIC(12,2) DEFAULT 0,
  min_total NUMERIC(12,2) DEFAULT 0,
  max_uses INT DEFAULT 0,
  used INT DEFAULT 0,
  active BOOLEAN DEFAULT TRUE,
  created_at TIMESTAMPTZ DEFAULT now(),
  UNIQUE(shop_id, code)
);
CREATE INDEX IF NOT EXISTS idx_coupons_shop ON coupons(shop_id);
CREATE TABLE IF NOT EXISTS ratings (
  id BIGSERIAL PRIMARY KEY,
  shop_id BIGINT NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
  order_id BIGINT UNIQUE NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  stars INT NOT NULL,
  comment TEXT DEFAULT '',
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_ratings_shop ON ratings(shop_id);
CREATE TABLE IF NOT EXISTS shop_visits (
  shop_id BIGINT NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
  day DATE NOT NULL,
  count INT DEFAULT 0,
  PRIMARY KEY (shop_id, day)
);
"""


def init():
    global _pool
    dsn = cfg.DATABASE_URL.replace("sslmode=verify-full", "sslmode=require")
    _pool = ConnectionPool(dsn, min_size=1, max_size=6, open=True, kwargs={"row_factory": dict_row})
    with _pool.connection() as conn:
        conn.execute(SCHEMA)
        conn.commit()
        for k, v in cfg.DEFAULT_SETTINGS.items():
            conn.execute("INSERT INTO settings(key,value) VALUES(%s,%s::jsonb) ON CONFLICT (key) DO NOTHING",
                         (k, json.dumps(v, ensure_ascii=False)))
        conn.commit()
    log.info("db ready")


def _pool_or_init():
    if _pool is None:
        init()
    return _pool


def q(sql, args=()):
    with _pool_or_init().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            rows = cur.fetchall() if cur.description else []
            conn.commit()
            return rows


def q1(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql, args=()):
    with _pool_or_init().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            row = cur.fetchone() if cur.description else None
            conn.commit()
            return row


def setting(key, default=None):
    row = q1("SELECT value FROM settings WHERE key=%s", (key,))
    if row is None:
        return default if default is not None else cfg.DEFAULT_SETTINGS.get(key)
    return row["value"]


def set_setting(key, value):
    ex("INSERT INTO settings(key,value) VALUES(%s,%s::jsonb) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
       (key, json.dumps(value, ensure_ascii=False)))


ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def new_shop_code():
    for _ in range(20):
        code = "".join(secrets.choice(ALPHABET) for _ in range(6))
        if not q1("SELECT 1 AS x FROM shops WHERE code=%s", (code,)):
            return code
    return secrets.token_hex(4)


def new_order_code():
    for _ in range(20):
        code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
        if not q1("SELECT 1 AS x FROM orders WHERE code=%s", (code,)):
            return code
    return secrets.token_hex(4)


def get_shop_by_owner(tg_id):
    return q1("SELECT * FROM shops WHERE owner_tg=%s ORDER BY id DESC LIMIT 1", (tg_id,))


def get_shop_by_code(code):
    return q1("SELECT * FROM shops WHERE code=%s", (code,))


def get_shop(shop_id):
    return q1("SELECT * FROM shops WHERE id=%s", (shop_id,))


def get_state(tg_id):
    return q1("SELECT * FROM bot_state WHERE tg_id=%s", (tg_id,))


def set_state(tg_id, state, data=None):
    ex("""INSERT INTO bot_state(tg_id,state,data,updated_at) VALUES(%s,%s,%s::jsonb,now())
          ON CONFLICT (tg_id) DO UPDATE SET state=EXCLUDED.state, data=EXCLUDED.data, updated_at=now()""",
       (tg_id, state, json.dumps(data or {}, ensure_ascii=False)))


def clear_state(tg_id):
    ex("DELETE FROM bot_state WHERE tg_id=%s", (tg_id,))


def shop_open(shop):
    """Can the shop currently accept orders?"""
    now = datetime.now(timezone.utc)
    if not shop or shop["status"] == "paused":
        return False
    if shop["status"] == "active" and shop["plan_expires_at"] and shop["plan_expires_at"] > now:
        return True
    if shop["status"] == "trial" and shop["trial_ends_at"] and shop["trial_ends_at"] > now:
        return True
    return False


def product_limit(shop):
    if shop["plan"] == "pro":
        return 0
    return shop["max_products"] or 0
