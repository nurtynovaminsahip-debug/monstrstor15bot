import sqlite3
import os
from typing import Optional, List, Dict, Any

DB_PATH = os.path.join(os.path.dirname(__file__), "monsterstore.db")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id     INTEGER PRIMARY KEY,
                username        TEXT,
                first_name      TEXT,
                balance         REAL DEFAULT 0,
                purchases_count INTEGER DEFAULT 0,
                deposits_count  INTEGER DEFAULT 0,
                agreed_to_policy INTEGER DEFAULT 0,
                referrer_id     INTEGER,
                active_promo_id INTEGER,
                created_at      TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS admins (
                telegram_id INTEGER PRIMARY KEY,
                added_at    TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS categories (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                is_active  INTEGER DEFAULT 1,
                position   INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS subcategories (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id INTEGER NOT NULL,
                name        TEXT NOT NULL,
                is_active   INTEGER DEFAULT 1,
                FOREIGN KEY (category_id) REFERENCES categories(id)
            );

            CREATE TABLE IF NOT EXISTS products (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                category_id     INTEGER,
                subcategory_id  INTEGER,
                name            TEXT NOT NULL,
                description     TEXT,
                price_rub       REAL DEFAULT 0,
                price_stars     INTEGER DEFAULT 0,
                stock           INTEGER DEFAULT -1,
                delivery_type   TEXT DEFAULT 'manual',
                delivery_content TEXT,
                accept_stars    INTEGER DEFAULT 1,
                accept_rubles   INTEGER DEFAULT 1,
                accept_balance  INTEGER DEFAULT 1,
                is_active       INTEGER DEFAULT 1,
                created_at      TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (category_id) REFERENCES categories(id),
                FOREIGN KEY (subcategory_id) REFERENCES subcategories(id)
            );

            CREATE TABLE IF NOT EXISTS purchases (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      INTEGER NOT NULL,
                product_id   INTEGER,
                product_name TEXT,
                amount_rub   REAL DEFAULT 0,
                amount_stars INTEGER DEFAULT 0,
                payment_method TEXT,
                status       TEXT DEFAULT 'pending',
                created_at   TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS promo_codes (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                code             TEXT UNIQUE NOT NULL,
                discount_percent REAL DEFAULT 0,
                bonus_balance    REAL DEFAULT 0,
                description      TEXT,
                min_amount       REAL DEFAULT 0,
                max_uses         INTEGER DEFAULT -1,
                uses_count       INTEGER DEFAULT 0,
                is_active        INTEGER DEFAULT 1,
                created_at       TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS user_promos (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      INTEGER NOT NULL,
                promo_id     INTEGER NOT NULL,
                activated_at TEXT DEFAULT (datetime('now')),
                UNIQUE(user_id, promo_id)
            );

            CREATE TABLE IF NOT EXISTS support_threads (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id             INTEGER NOT NULL,
                forwarded_msg_id    INTEGER NOT NULL,
                created_at          TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS topups (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id        INTEGER NOT NULL,
                amount         REAL NOT NULL,
                payment_method TEXT,
                status         TEXT DEFAULT 'pending',
                created_at     TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS referrals (
                referrer_id INTEGER NOT NULL,
                referee_id  INTEGER PRIMARY KEY NOT NULL,
                created_at  TEXT DEFAULT (datetime('now'))
            );
        """)
        conn.commit()


# ── Users ──────────────────────────────────────────────────────────────────

def upsert_user(telegram_id: int, username: str = None, first_name: str = None):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (telegram_id, username, first_name) VALUES (?, ?, ?)",
            (telegram_id, username, first_name)
        )
        conn.execute(
            "UPDATE users SET username=?, first_name=? WHERE telegram_id=?",
            (username, first_name, telegram_id)
        )
        conn.commit()


def get_user(telegram_id: int) -> Optional[Dict]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
        return dict(row) if row else None


def set_agreed(telegram_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE users SET agreed_to_policy=1 WHERE telegram_id=?", (telegram_id,))
        conn.commit()


def get_balance(telegram_id: int) -> float:
    user = get_user(telegram_id)
    return user["balance"] if user else 0.0


def add_balance(telegram_id: int, amount: float):
    with get_conn() as conn:
        conn.execute("UPDATE users SET balance=balance+?, deposits_count=deposits_count+1 WHERE telegram_id=?",
                     (amount, telegram_id))
        conn.commit()


def deduct_balance(telegram_id: int, amount: float) -> bool:
    with get_conn() as conn:
        user = conn.execute("SELECT balance FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
        if not user or user["balance"] < amount:
            return False
        conn.execute("UPDATE users SET balance=balance-? WHERE telegram_id=?", (amount, telegram_id))
        conn.commit()
        return True


def set_referrer(referee_id: int, referrer_id: int):
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO referrals (referrer_id, referee_id) VALUES (?, ?)",
                     (referrer_id, referee_id))
        conn.commit()


def get_referral_count(user_id: int) -> int:
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) as cnt FROM referrals WHERE referrer_id=?", (user_id,)).fetchone()
        return row["cnt"] if row else 0


def pay_referral_bonus(referee_id: int, purchase_amount_rub: float, referral_percent: int = 15):
    with get_conn() as conn:
        row = conn.execute("SELECT referrer_id FROM referrals WHERE referee_id=?", (referee_id,)).fetchone()
        if row:
            bonus = purchase_amount_rub * referral_percent / 100
            conn.execute("UPDATE users SET balance=balance+? WHERE telegram_id=?",
                         (bonus, row["referrer_id"]))
            conn.commit()
            return row["referrer_id"], bonus
    return None, 0


def get_all_users() -> List[Dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM users").fetchall()
        return [dict(r) for r in rows]


def get_user_stats() -> Dict:
    with get_conn() as conn:
        total_users = conn.execute("SELECT COUNT(*) as c FROM users").fetchone()["c"]
        total_purchases = conn.execute("SELECT COUNT(*) as c FROM purchases WHERE status='completed'").fetchone()["c"]
        total_revenue = conn.execute(
            "SELECT COALESCE(SUM(amount_rub),0) as s FROM purchases WHERE status='completed'"
        ).fetchone()["s"]
        total_stars = conn.execute(
            "SELECT COALESCE(SUM(amount_stars),0) as s FROM purchases WHERE status='completed'"
        ).fetchone()["s"]
        return {
            "total_users": total_users,
            "total_purchases": total_purchases,
            "total_revenue": total_revenue,
            "total_stars": total_stars,
        }


def get_active_promo(user_id: int) -> Optional[Dict]:
    with get_conn() as conn:
        row = conn.execute(
            """SELECT p.* FROM promo_codes p
               JOIN user_promos up ON p.id=up.promo_id
               WHERE up.user_id=? AND p.is_active=1
               ORDER BY up.activated_at DESC LIMIT 1""",
            (user_id,)
        ).fetchone()
        return dict(row) if row else None


def set_user_promo(user_id: int, promo_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE users SET active_promo_id=? WHERE telegram_id=?", (promo_id, user_id))
        conn.commit()


def clear_user_promo(user_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE users SET active_promo_id=NULL WHERE telegram_id=?", (user_id,))
        conn.commit()


# ── Admins ─────────────────────────────────────────────────────────────────

def is_admin(telegram_id: int, primary_admin_id: int) -> bool:
    if telegram_id == primary_admin_id:
        return True
    with get_conn() as conn:
        row = conn.execute("SELECT 1 FROM admins WHERE telegram_id=?", (telegram_id,)).fetchone()
        return row is not None


def add_admin(telegram_id: int):
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO admins (telegram_id) VALUES (?)", (telegram_id,))
        conn.commit()


def remove_admin(telegram_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM admins WHERE telegram_id=?", (telegram_id,))
        conn.commit()


def get_all_admins() -> List[int]:
    with get_conn() as conn:
        rows = conn.execute("SELECT telegram_id FROM admins").fetchall()
        return [r["telegram_id"] for r in rows]


# ── Categories ─────────────────────────────────────────────────────────────

def get_categories() -> List[Dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM categories WHERE is_active=1 ORDER BY position, id"
        ).fetchall()
        return [dict(r) for r in rows]


def add_category(name: str) -> int:
    with get_conn() as conn:
        cursor = conn.execute("INSERT INTO categories (name) VALUES (?)", (name,))
        conn.commit()
        return cursor.lastrowid


def delete_category(cat_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE categories SET is_active=0 WHERE id=?", (cat_id,))
        conn.commit()


# ── Subcategories ──────────────────────────────────────────────────────────

def get_subcategories(category_id: int) -> List[Dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM subcategories WHERE category_id=? AND is_active=1 ORDER BY id",
            (category_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def add_subcategory(category_id: int, name: str) -> int:
    with get_conn() as conn:
        cursor = conn.execute(
            "INSERT INTO subcategories (category_id, name) VALUES (?, ?)", (category_id, name)
        )
        conn.commit()
        return cursor.lastrowid


def delete_subcategory(sub_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE subcategories SET is_active=0 WHERE id=?", (sub_id,))
        conn.commit()


# ── Products ───────────────────────────────────────────────────────────────

def get_products(category_id: int = None, subcategory_id: int = None) -> List[Dict]:
    with get_conn() as conn:
        if subcategory_id:
            rows = conn.execute(
                "SELECT * FROM products WHERE subcategory_id=? AND is_active=1 ORDER BY id",
                (subcategory_id,)
            ).fetchall()
        elif category_id:
            rows = conn.execute(
                "SELECT * FROM products WHERE category_id=? AND subcategory_id IS NULL AND is_active=1 ORDER BY id",
                (category_id,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM products WHERE is_active=1 ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def get_product(product_id: int) -> Optional[Dict]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        return dict(row) if row else None


def add_product(data: Dict) -> int:
    with get_conn() as conn:
        cursor = conn.execute(
            """INSERT INTO products
               (category_id, subcategory_id, name, description, price_rub, price_stars,
                stock, delivery_type, accept_stars, accept_rubles, accept_balance)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data.get("category_id"), data.get("subcategory_id"),
                data["name"], data.get("description", ""),
                data.get("price_rub", 0), data.get("price_stars", 0),
                data.get("stock", -1), data.get("delivery_type", "manual"),
                data.get("accept_stars", 1), data.get("accept_rubles", 1),
                data.get("accept_balance", 1),
            )
        )
        conn.commit()
        return cursor.lastrowid


def delete_product(product_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE products SET is_active=0 WHERE id=?", (product_id,))
        conn.commit()


def decrement_stock(product_id: int) -> bool:
    """Decrements stock. Returns True if product just sold out (stock hit 0)."""
    with get_conn() as conn:
        prod = conn.execute("SELECT stock FROM products WHERE id=?", (product_id,)).fetchone()
        if prod and prod["stock"] > 0:
            new_stock = prod["stock"] - 1
            if new_stock == 0:
                conn.execute(
                    "UPDATE products SET stock=0, is_active=0 WHERE id=?",
                    (product_id,)
                )
                conn.commit()
                return True
            else:
                conn.execute(
                    "UPDATE products SET stock=stock-1 WHERE id=?",
                    (product_id,)
                )
                conn.commit()
    return False


def restore_stock(product_id: int, qty: int):
    with get_conn() as conn:
        conn.execute(
            "UPDATE products SET stock=?, is_active=1 WHERE id=?",
            (qty, product_id)
        )
        conn.commit()


# ── Purchases ──────────────────────────────────────────────────────────────

def add_purchase(user_id: int, product_id: int, product_name: str,
                 amount_rub: float, amount_stars: int, payment_method: str,
                 status: str = "pending") -> int:
    with get_conn() as conn:
        cursor = conn.execute(
            """INSERT INTO purchases
               (user_id, product_id, product_name, amount_rub, amount_stars, payment_method, status)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, product_id, product_name, amount_rub, amount_stars, payment_method, status)
        )
        if status == "completed":
            conn.execute(
                "UPDATE users SET purchases_count=purchases_count+1 WHERE telegram_id=?",
                (user_id,)
            )
        conn.commit()
        return cursor.lastrowid


def complete_purchase(purchase_id: int):
    with get_conn() as conn:
        purchase = conn.execute("SELECT * FROM purchases WHERE id=?", (purchase_id,)).fetchone()
        if purchase and purchase["status"] != "completed":
            conn.execute("UPDATE purchases SET status='completed' WHERE id=?", (purchase_id,))
            conn.execute(
                "UPDATE users SET purchases_count=purchases_count+1 WHERE telegram_id=?",
                (purchase["user_id"],)
            )
            conn.commit()


def get_purchase_history(user_id: int) -> List[Dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM purchases WHERE user_id=? ORDER BY created_at DESC LIMIT 20",
            (user_id,)
        ).fetchall()
        return [dict(r) for r in rows]


# ── Promo codes ────────────────────────────────────────────────────────────

def get_promo_by_code(code: str) -> Optional[Dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM promo_codes WHERE code=? AND is_active=1", (code,)
        ).fetchone()
        return dict(row) if row else None


def add_promo(code: str, discount_percent: float, bonus_balance: float,
              description: str, min_amount: float, max_uses: int) -> int:
    with get_conn() as conn:
        cursor = conn.execute(
            """INSERT INTO promo_codes
               (code, discount_percent, bonus_balance, description, min_amount, max_uses)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (code, discount_percent, bonus_balance, description, min_amount, max_uses)
        )
        conn.commit()
        return cursor.lastrowid


def activate_promo(user_id: int, promo_id: int) -> bool:
    with get_conn() as conn:
        try:
            conn.execute(
                "INSERT INTO user_promos (user_id, promo_id) VALUES (?, ?)",
                (user_id, promo_id)
            )
            conn.execute(
                "UPDATE promo_codes SET uses_count=uses_count+1 WHERE id=?",
                (promo_id,)
            )
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False


def has_used_promo(user_id: int, promo_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM user_promos WHERE user_id=? AND promo_id=?",
            (user_id, promo_id)
        ).fetchone()
        return row is not None


def get_all_promos() -> List[Dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM promo_codes ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


def toggle_promo(promo_id: int):
    with get_conn() as conn:
        conn.execute(
            "UPDATE promo_codes SET is_active = CASE WHEN is_active=1 THEN 0 ELSE 1 END WHERE id=?",
            (promo_id,)
        )
        conn.commit()


# ── Support ────────────────────────────────────────────────────────────────

def add_support_thread(user_id: int, forwarded_msg_id: int):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO support_threads (user_id, forwarded_msg_id) VALUES (?, ?)",
            (user_id, forwarded_msg_id)
        )
        conn.commit()


def get_user_by_forwarded_msg(forwarded_msg_id: int) -> Optional[int]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id FROM support_threads WHERE forwarded_msg_id=?",
            (forwarded_msg_id,)
        ).fetchone()
        return row["user_id"] if row else None
