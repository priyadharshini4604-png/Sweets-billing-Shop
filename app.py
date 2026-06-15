from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from functools import wraps
from itertools import combinations
import json
import os
import sqlite3
import sys

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "sweetshop.db")
ADMIN_TOKEN = os.environ.get("PAARY_ADMIN_TOKEN", "paary-admin-2026")
LOYALTY_POINTS_PER_100 = 5

BLOG_SEED_POSTS = [
    {
        "title": "How To Serve Milk Sweets For Evening Guests",
        "slug": "serve-milk-sweets-evening-guests",
        "summary": "Pair milk sweets with warm badam milk or light filter coffee for a classic Tamil welcome.",
        "category": "Serving Tip",
        "content": "Plate milk sweets in small portions, add roasted nuts on the side, and serve after savory snacks so the sweetness feels richer.",
        "tags": "milk sweets, hosting, traditional",
    },
    {
        "title": "Festival Gift Box Pairings From Arni To Thiruvannamalai",
        "slug": "festival-gift-box-pairings",
        "summary": "Blend laddoo, milk cake, bakery rusks, and a savory bite for a balanced family gift box.",
        "category": "Recipe",
        "content": "A good festive box mixes soft, rich, crunchy, and lightly salted items. Try 2 milk sweets, 1 ghee sweet, 1 bakery item, and 1 snack.",
        "tags": "gift box, festival, assortment",
    },
    {
        "title": "Serving Jalebi The Traditional Way",
        "slug": "serving-jalebi-traditional-way",
        "summary": "Serve jalebi warm with thick curd or rabri for a familiar celebratory finish.",
        "category": "Serving Tip",
        "content": "Warm jalebi for a few minutes before service, then plate with chilled curd or rabri and chopped pistachio for contrast.",
        "tags": "jalebi, serving, tradition",
    },
]

STORE_LOCATIONS = ["Arni", "Thiruvannamalai"]
DEFAULT_CATEGORY = "Quality Sweets"

app = Flask(__name__, static_folder=BASE_DIR, static_url_path="")
CORS(app)


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def table_columns(db, table_name):
    return {
        row["name"]
        for row in db.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def ensure_column(db, table_name, column_name, definition):
    if column_name not in table_columns(db, table_name):
        db.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")


def seed_blog_posts(db):
    count = db.execute("SELECT COUNT(*) AS total FROM blog_posts").fetchone()["total"]
    if count:
        return
    for post in BLOG_SEED_POSTS:
        db.execute(
            """
            INSERT INTO blog_posts (title, slug, summary, category, content, tags)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                post["title"],
                post["slug"],
                post["summary"],
                post["category"],
                post["content"],
                post["tags"],
            ),
        )


def apply_runtime_migrations():
    db = get_db()
    ensure_column(db, "products", "expiry_date", "TEXT")
    ensure_column(db, "products", "discount_active", "INTEGER DEFAULT 0")
    ensure_column(db, "products", "discounted_price", "REAL")
    ensure_column(db, "products", "offer_tag", "TEXT DEFAULT ''")
    ensure_column(db, "sales", "store_location", "TEXT DEFAULT 'Arni'")
    ensure_column(db, "sales", "order_channel", "TEXT DEFAULT 'shop'")
    ensure_column(db, "customers", "loyalty_points", "INTEGER DEFAULT 0")

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS loyalty_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            sale_id INTEGER,
            points_earned INTEGER NOT NULL DEFAULT 0,
            points_redeemed INTEGER NOT NULL DEFAULT 0,
            note TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (customer_id) REFERENCES customers(id),
            FOREIGN KEY (sale_id) REFERENCES sales(id)
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS blog_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            slug TEXT NOT NULL UNIQUE,
            summary TEXT DEFAULT '',
            category TEXT DEFAULT 'Serving Tip',
            content TEXT NOT NULL,
            tags TEXT DEFAULT '',
            is_published INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now'))
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS gift_box_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT DEFAULT '',
            customer_phone TEXT DEFAULT '',
            store_location TEXT DEFAULT 'Arni',
            total_amount REAL DEFAULT 0,
            items_json TEXT DEFAULT '[]',
            created_at TEXT DEFAULT (datetime('now'))
        )
        """
    )
    db.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_sales_store_location
        ON sales(store_location)
        """
    )
    db.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_products_expiry_date
        ON products(expiry_date)
        """
    )
    seed_blog_posts(db)
    db.commit()
    db.close()


def init_db():
    db = get_db()
    existing_tables = db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    if not existing_tables:
        with open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8", errors="ignore") as handle:
            db.executescript(handle.read())
        db.commit()
    db.close()
    apply_runtime_migrations()


def parse_date(value):
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def db_category(category):
    return "Sweets" if category in {"Quality Sweets", "Sweets"} else category


def present_category(category):
    return "Quality Sweets" if category == "Sweets" else category


def calculate_expiry_date(product_row):
    if product_row.get("expiry_date"):
        return parse_date(product_row["expiry_date"])
    prep = parse_date(product_row.get("preparation_date"))
    expiry_days = product_row.get("expiry_days")
    if prep and expiry_days is not None:
        return prep + timedelta(days=int(expiry_days))
    return None


def sync_product_expiry_fields(db, product_id):
    product = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if not product:
        return None
    product_dict = dict(product)
    expiry = calculate_expiry_date(product_dict)
    expiry_text = expiry.isoformat() if expiry else None
    db.execute("UPDATE products SET expiry_date = ? WHERE id = ?", (expiry_text, product_id))
    return expiry


def current_discount_state(product_row, reference_time=None):
    reference_time = reference_time or datetime.now()
    expiry = calculate_expiry_date(product_row)
    base_price = float(product_row["price_per_kg"])
    if not expiry:
        return {
            "expiry_date": None,
            "days_until_expiry": None,
            "discount_active": False,
            "discounted_price": base_price,
            "offer_tag": "",
            "expiry_status": "fresh",
            "freshness_score": 100,
        }

    days_left = (expiry - reference_time.date()).days
    discount_active = reference_time + timedelta(hours=48) >= datetime.combine(
        expiry, datetime.min.time()
    )
    discounted_price = round(base_price * 0.5, 2) if discount_active else base_price
    total_days = max(int(product_row.get("expiry_days") or 1), 1)
    freshness = max(0, min(100, int((max(days_left, 0) / total_days) * 100)))
    if days_left < 0:
        expiry_status = "expired"
    elif days_left <= 2:
        expiry_status = "critical"
    elif days_left <= 4:
        expiry_status = "warning"
    else:
        expiry_status = "fresh"

    return {
        "expiry_date": expiry.isoformat(),
        "days_until_expiry": days_left,
        "discount_active": discount_active,
        "discounted_price": discounted_price,
        "offer_tag": "50% Offer" if discount_active else "",
        "expiry_status": expiry_status,
        "freshness_score": freshness,
    }


def serialize_product(product_row):
    product = dict(product_row)
    product["category"] = present_category(product.get("category"))
    pricing = current_discount_state(product)
    product.update(pricing)
    product["effective_price_per_kg"] = pricing["discounted_price"]
    product["flash_sale_active"] = pricing["discount_active"]
    product["flash_sale_price"] = pricing["discounted_price"]
    return product


def require_admin(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        token = request.headers.get("X-Admin-Token") or request.args.get("token")
        if token != ADMIN_TOKEN:
            return jsonify({"error": "Admin authentication required"}), 401
        return view_func(*args, **kwargs)

    return wrapped


def get_or_create_customer(db, name, phone, address=""):
    if phone:
        existing = db.execute(
            "SELECT * FROM customers WHERE phone = ? ORDER BY id LIMIT 1",
            (phone,),
        ).fetchone()
        if existing:
            return existing
    cursor = db.execute(
        "INSERT INTO customers (name, phone, address) VALUES (?, ?, ?)",
        (name or "Guest Customer", phone or "", address or ""),
    )
    return db.execute("SELECT * FROM customers WHERE id = ?", (cursor.lastrowid,)).fetchone()


def award_loyalty_points(db, customer_id, sale_id, total_amount):
    points = int(total_amount // 100) * LOYALTY_POINTS_PER_100
    if points <= 0:
        return 0
    db.execute(
        "UPDATE customers SET loyalty_points = COALESCE(loyalty_points, 0) + ? WHERE id = ?",
        (points, customer_id),
    )
    db.execute(
        """
        INSERT INTO loyalty_transactions (customer_id, sale_id, points_earned, note)
        VALUES (?, ?, ?, ?)
        """,
        (customer_id, sale_id, points, "Points earned from purchase"),
    )
    return points


def load_transactions(db, days=120):
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    rows = db.execute(
        """
        SELECT sale_id, product_id
        FROM sale_items si
        JOIN sales s ON s.id = si.sale_id
        WHERE DATE(s.sale_time) >= ?
        ORDER BY sale_id
        """,
        (cutoff,),
    ).fetchall()
    baskets = defaultdict(set)
    for row in rows:
        baskets[row["sale_id"]].add(row["product_id"])
    return [sorted(items) for items in baskets.values() if items]


def apriori_rules(transactions, min_support_count=2, min_confidence=0.2):
    item_counts = Counter()
    pair_counts = Counter()

    for basket in transactions:
        unique_items = sorted(set(basket))
        item_counts.update(unique_items)
        pair_counts.update(combinations(unique_items, 2))

    rules = []
    transaction_total = max(len(transactions), 1)
    for (a, b), support_count in pair_counts.items():
        if support_count < min_support_count:
            continue
        support = support_count / transaction_total
        conf_ab = support_count / item_counts[a]
        conf_ba = support_count / item_counts[b]
        if conf_ab >= min_confidence:
            rules.append(
                {
                    "antecedent": [a],
                    "consequent": b,
                    "support": support,
                    "confidence": conf_ab,
                    "support_count": support_count,
                }
            )
        if conf_ba >= min_confidence:
            rules.append(
                {
                    "antecedent": [b],
                    "consequent": a,
                    "support": support,
                    "confidence": conf_ba,
                    "support_count": support_count,
                }
            )
    return rules


def build_recommendations(db, cart_product_ids):
    cart_ids = {int(pid) for pid in cart_product_ids if pid is not None}
    if not cart_ids:
        return []

    products = {
        row["id"]: serialize_product(row)
        for row in db.execute(
            """
            SELECT p.*, i.stock_kg, i.low_stock_threshold
            FROM products p
            LEFT JOIN inventory i ON i.product_id = p.id
            WHERE p.is_active = 1
            """
        ).fetchall()
    }

    rules = apriori_rules(load_transactions(db))
    scores = defaultdict(float)
    reasons = {}

    for rule in rules:
        antecedent = set(rule["antecedent"])
        consequent = rule["consequent"]
        if antecedent.issubset(cart_ids) and consequent not in cart_ids and consequent in products:
            score = rule["confidence"] * 100 + rule["support_count"]
            scores[consequent] += score
            reasons[consequent] = (
                f"Popular with {products[next(iter(antecedent))]['name']} buyers"
            )

    if not scores:
        rows = db.execute(
            """
            SELECT si.product_id, SUM(si.item_total) AS revenue
            FROM sale_items si
            JOIN sales s ON s.id = si.sale_id
            WHERE DATE(s.sale_time) >= ?
            GROUP BY si.product_id
            ORDER BY revenue DESC
            LIMIT 8
            """,
            ((date.today() - timedelta(days=30)).isoformat(),),
        ).fetchall()
        for row in rows:
            if row["product_id"] not in cart_ids and row["product_id"] in products:
                scores[row["product_id"]] += float(row["revenue"] or 0) / 100
                reasons[row["product_id"]] = "Strong recent seller"

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:4]
    return [
        {
            "product_id": product_id,
            "name": products[product_id]["name"],
            "category": products[product_id]["category"],
            "price_per_kg": products[product_id]["discounted_price"],
            "original_price": products[product_id]["price_per_kg"],
            "discount_active": products[product_id]["discount_active"],
            "offer_tag": products[product_id]["offer_tag"],
            "stock_kg": products[product_id].get("stock_kg", 0),
            "pairing_score": round(score, 2),
            "reason": reasons.get(product_id, "Frequently bought together"),
        }
        for product_id, score in ranked
    ]


def run_expiry_discount_engine():
    db = get_db()
    products = db.execute("SELECT * FROM products WHERE is_active = 1").fetchall()
    updated = []
    for row in products:
        product = dict(row)
        pricing = current_discount_state(product)
        db.execute(
            """
            UPDATE products
            SET expiry_date = ?, discount_active = ?, discounted_price = ?, offer_tag = ?
            WHERE id = ?
            """,
            (
                pricing["expiry_date"],
                1 if pricing["discount_active"] else 0,
                pricing["discounted_price"],
                pricing["offer_tag"],
                product["id"],
            ),
        )
        if pricing["discount_active"]:
            updated.append(
                {
                    "product_id": product["id"],
                    "name": product["name"],
                    "discounted_price": pricing["discounted_price"],
                    "offer_tag": pricing["offer_tag"],
                    "expiry_date": pricing["expiry_date"],
                }
            )
    db.commit()
    db.close()
    return {
        "ran_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "discounted_products": updated,
        "discount_count": len(updated),
    }


def build_dashboard_payload(db, days=7):
    today = date.today().isoformat()
    since = (date.today() - timedelta(days=max(days - 1, 0))).isoformat()

    today_sales = db.execute(
        """
        SELECT COUNT(*) AS count, COALESCE(SUM(total_amount), 0) AS revenue
        FROM sales
        WHERE DATE(sale_time) = ?
        """,
        (today,),
    ).fetchone()

    weekly = db.execute(
        """
        SELECT DATE(sale_time) AS day,
               COALESCE(SUM(total_amount), 0) AS revenue,
               COUNT(*) AS orders,
               COALESCE(SUM(total_amount), 0) * 0.70 AS profit
        FROM sales
        WHERE DATE(sale_time) >= ?
        GROUP BY DATE(sale_time)
        ORDER BY day
        """,
        (since,),
    ).fetchall()

    top_items = db.execute(
        """
        SELECT p.name,
               SUM(si.weight_grams) / 1000.0 AS total_kg,
               SUM(si.item_total) AS revenue,
               SUM(si.item_total) * 0.70 AS profit
        FROM sale_items si
        JOIN products p ON p.id = si.product_id
        JOIN sales s ON s.id = si.sale_id
        WHERE DATE(s.sale_time) >= ?
        GROUP BY p.id
        ORDER BY revenue DESC
        LIMIT 5
        """,
        (since,),
    ).fetchall()

    peak_hours = db.execute(
        """
        SELECT strftime('%H', sale_time) AS hour, COUNT(*) AS count
        FROM sales
        WHERE DATE(sale_time) >= ?
        GROUP BY hour
        ORDER BY count DESC
        LIMIT 8
        """,
        (since,),
    ).fetchall()

    low_stock_alerts = db.execute(
        """
        SELECT p.name, i.stock_kg, i.low_stock_threshold
        FROM inventory i
        JOIN products p ON p.id = i.product_id
        WHERE p.is_active = 1 AND i.stock_kg <= i.low_stock_threshold
        ORDER BY i.stock_kg ASC
        """
    ).fetchall()

    expiry_alerts = []
    for row in db.execute("SELECT * FROM products WHERE is_active = 1").fetchall():
        pricing = current_discount_state(dict(row))
        if pricing["expiry_status"] in {"critical", "expired"}:
            expiry_alerts.append(
                {
                    "name": row["name"],
                    "days_left": pricing["days_until_expiry"],
                    "status": pricing["expiry_status"],
                    "category": row["category"],
                }
            )

    at_risk_customers = db.execute(
        """
        SELECT c.id,
               c.name,
               c.phone,
               COUNT(DISTINCT s.id) AS total_visits,
               COALESCE(SUM(s.total_amount), 0) AS lifetime_value,
               MAX(s.sale_time) AS last_visit,
               JULIANDAY('now') - JULIANDAY(MAX(s.sale_time)) AS days_since_visit
        FROM customers c
        JOIN sales s ON s.customer_phone = c.phone AND c.phone != ''
        GROUP BY c.id
        HAVING lifetime_value >= 500 AND days_since_visit >= 14
        ORDER BY lifetime_value DESC
        LIMIT 8
        """
    ).fetchall()

    wastage_heatmap = db.execute(
        """
        SELECT p.category,
               COUNT(*) AS product_count,
               COALESCE(AVG(CASE
                   WHEN p.expiry_date IS NOT NULL THEN
                       MAX(0, MIN(100,
                           ((JULIANDAY(p.expiry_date) - JULIANDAY('now')) / MAX(p.expiry_days, 1)) * 100
                       ))
                   ELSE 100
               END), 100) AS avg_freshness_score
        FROM products p
        WHERE p.is_active = 1
        GROUP BY p.category
        """
    ).fetchall()

    staffing_suggestions = []
    for row in peak_hours:
        order_count = row["count"]
        hour = int(row["hour"])
        if order_count >= 10:
            recommended_staff = 3
            level = "High"
        elif order_count >= 5:
            recommended_staff = 2
            level = "Medium"
        else:
            recommended_staff = 1
            level = "Low"
        staffing_suggestions.append(
            {
                "hour": row["hour"],
                "time_str": f"{hour:02d}:00 - {hour + 1:02d}:00",
                "order_count": order_count,
                "recommended_staff": recommended_staff,
                "traffic_level": level,
                "message": f"{level} traffic window. Keep {recommended_staff} service counter(s) active.",
            }
        )

    return {
        "today": {
            "count": today_sales["count"],
            "revenue": float(today_sales["revenue"] or 0),
            "profit": round(float(today_sales["revenue"] or 0) * 0.70, 2),
            "margin_pct": 70,
        },
        "weekly_trend": [dict(row) for row in weekly],
        "top_items": [dict(row) for row in top_items],
        "peak_hours": [dict(row) for row in peak_hours],
        "low_stock_alerts": [dict(row) for row in low_stock_alerts],
        "expiry_alerts": expiry_alerts,
        "at_risk_customers": [dict(row) for row in at_risk_customers],
        "wastage_heatmap": [
            {
                **dict(row),
                "avg_risk_score": max(0, 100 - round(float(row["avg_freshness_score"] or 0))),
                "critical_count": 0,
                "warning_count": 0,
            }
            for row in wastage_heatmap
        ],
        "staffing_suggestions": staffing_suggestions,
        "cost_ratio": 0.30,
    }


@app.route("/")
def home():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/api/products", methods=["GET"])
def get_products():
    db = get_db()
    rows = db.execute(
        """
        SELECT p.*, i.stock_kg, i.low_stock_threshold
        FROM products p
        LEFT JOIN inventory i ON i.product_id = p.id
        WHERE p.is_active = 1
        ORDER BY p.name
        """
    ).fetchall()
    products = [serialize_product(row) for row in rows]
    db.close()
    return jsonify(products)


@app.route("/api/products", methods=["POST"])
def add_product():
    data = request.json or {}
    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO products (name, price_per_kg, category, expiry_days, preparation_date, description)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            data["name"],
            data["price_per_kg"],
            db_category(data.get("category", DEFAULT_CATEGORY)),
            data.get("expiry_days", 7),
            data.get("preparation_date", date.today().isoformat()),
            data.get("description", ""),
        ),
    )
    product_id = cursor.lastrowid
    db.execute(
        """
        INSERT INTO inventory (product_id, stock_kg, low_stock_threshold)
        VALUES (?, ?, ?)
        """,
        (product_id, data.get("initial_stock", 0), data.get("low_stock_threshold", 1.0)),
    )
    sync_product_expiry_fields(db, product_id)
    db.commit()
    db.close()
    run_expiry_discount_engine()
    return jsonify({"success": True, "product_id": product_id}), 201


@app.route("/api/products/<int:product_id>", methods=["PUT"])
def update_product(product_id):
    data = request.json or {}
    db = get_db()
    db.execute(
        """
        UPDATE products
        SET name = ?, price_per_kg = ?, category = ?, expiry_days = ?,
            preparation_date = ?, description = ?
        WHERE id = ?
        """,
        (
            data["name"],
            data["price_per_kg"],
            db_category(data.get("category", DEFAULT_CATEGORY)),
            data.get("expiry_days", 7),
            data.get("preparation_date", date.today().isoformat()),
            data.get("description", ""),
            product_id,
        ),
    )
    if "stock_kg" in data:
        db.execute(
            """
            UPDATE inventory
            SET stock_kg = ?, low_stock_threshold = ?
            WHERE product_id = ?
            """,
            (data["stock_kg"], data.get("low_stock_threshold", 1.0), product_id),
        )
    sync_product_expiry_fields(db, product_id)
    db.commit()
    db.close()
    run_expiry_discount_engine()
    return jsonify({"success": True})


@app.route("/api/products/<int:product_id>", methods=["DELETE"])
def delete_product(product_id):
    db = get_db()
    db.execute("UPDATE products SET is_active = 0 WHERE id = ?", (product_id,))
    db.commit()
    db.close()
    return jsonify({"success": True})


@app.route("/api/bills", methods=["POST"])
def create_bill():
    data = request.json or {}
    items = data.get("items", [])
    if not items:
        return jsonify({"error": "No items in bill"}), 400

    db = get_db()
    total_amount = 0.0
    enriched_items = []
    for item in items:
        product = db.execute("SELECT * FROM products WHERE id = ?", (item["product_id"],)).fetchone()
        if not product:
            db.close()
            return jsonify({"error": f"Product {item['product_id']} not found"}), 404

        pricing = current_discount_state(dict(product))
        price_per_kg = pricing["discounted_price"]
        weight_grams = float(item["weight_grams"])
        weight_kg = weight_grams / 1000.0
        item_total = round(price_per_kg * weight_kg, 2)
        total_amount += item_total
        enriched_items.append(
            {
                "product_id": item["product_id"],
                "product_name": product["name"],
                "category": present_category(product["category"]),
                "weight_grams": weight_grams,
                "weight_kg": weight_kg,
                "price_per_kg": price_per_kg,
                "original_price": float(product["price_per_kg"]),
                "discount_active": pricing["discount_active"],
                "offer_tag": pricing["offer_tag"],
                "item_total": item_total,
            }
        )

    cursor = db.execute(
        """
        INSERT INTO sales (
            customer_name, customer_phone, total_amount, payment_method,
            is_credit, sale_time, store_location, order_channel
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data.get("customer_name", "Walk-in"),
            data.get("customer_phone", ""),
            round(total_amount, 2),
            data.get("payment_method", "cash"),
            1 if data.get("is_credit") else 0,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            data.get("store_location", STORE_LOCATIONS[0]),
            data.get("order_channel", "shop"),
        ),
    )
    sale_id = cursor.lastrowid

    for item in enriched_items:
        db.execute(
            """
            INSERT INTO sale_items (sale_id, product_id, weight_grams, price_per_kg, item_total)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                sale_id,
                item["product_id"],
                item["weight_grams"],
                item["price_per_kg"],
                item["item_total"],
            ),
        )
        db.execute(
            """
            UPDATE inventory
            SET stock_kg = MAX(0, COALESCE(stock_kg, 0) - ?)
            WHERE product_id = ?
            """,
            (item["weight_kg"], item["product_id"]),
        )

    customer_payload = {}
    points_earned = 0
    if data.get("customer_phone") or data.get("customer_name"):
        customer = get_or_create_customer(
            db,
            data.get("customer_name", "Guest Customer"),
            data.get("customer_phone", ""),
            data.get("customer_address", ""),
        )
        points_earned = award_loyalty_points(db, customer["id"], sale_id, total_amount)
        customer_payload = {
            "customer_id": customer["id"],
            "customer_name": customer["name"],
            "loyalty_points": int(customer["loyalty_points"] or 0) + points_earned,
            "points_earned": points_earned,
        }
        if data.get("is_credit"):
            db.execute(
                """
                INSERT INTO credit_records (customer_id, sale_id, amount, type, note)
                VALUES (?, ?, ?, 'debit', ?)
                """,
                (customer["id"], sale_id, round(total_amount, 2), "Sale on credit"),
            )

    db.commit()
    db.close()

    return jsonify(
        {
            "success": True,
            "sale_id": sale_id,
            "total_amount": round(total_amount, 2),
            "bill_number": f"SW-{sale_id:05d}",
            "timestamp": datetime.now().strftime("%d %b %Y, %I:%M %p"),
            "items": enriched_items,
            "loyalty": customer_payload,
        }
    ), 201


@app.route("/api/bills/<int:sale_id>", methods=["GET"])
def get_bill(sale_id):
    db = get_db()
    sale = db.execute("SELECT * FROM sales WHERE id = ?", (sale_id,)).fetchone()
    if not sale:
        db.close()
        return jsonify({"error": "Bill not found"}), 404
    items = db.execute(
        """
        SELECT si.*, p.name AS product_name, p.category
        FROM sale_items si
        JOIN products p ON p.id = si.product_id
        WHERE si.sale_id = ?
        """,
        (sale_id,),
    ).fetchall()
    db.close()
    return jsonify(
        {
            "sale": dict(sale),
            "items": [{**dict(row), "category": present_category(row["category"])} for row in items],
        }
    )


@app.route("/api/recommendations/frequently-bought-together", methods=["POST"])
def frequently_bought_together():
    data = request.json or {}
    db = get_db()
    suggestions = build_recommendations(db, data.get("cart_product_ids", []))
    db.close()
    return jsonify({"title": "Complete Your Treat", "suggestions": suggestions})


@app.route("/api/smart-suggestions", methods=["POST"])
def smart_suggestions_alias():
    data = request.json or {}
    db = get_db()
    suggestions = build_recommendations(db, data.get("cart_product_ids", []))
    db.close()
    return jsonify({"suggestions": suggestions})


@app.route("/api/admin/discounts/run", methods=["POST"])
@require_admin
def admin_run_discount_engine():
    return jsonify(run_expiry_discount_engine())


@app.route("/api/admin/analytics", methods=["GET"])
@require_admin
def admin_analytics():
    db = get_db()
    days = int(request.args.get("days", 14))
    location = request.args.get("location")
    since = (date.today() - timedelta(days=max(days - 1, 0))).isoformat()
    filters = ["DATE(s.sale_time) >= ?"]
    params = [since]
    if location and location != "all":
        filters.append("s.store_location = ?")
        params.append(location)
    where_clause = " AND ".join(filters)

    daily_revenue = db.execute(
        f"""
        SELECT DATE(s.sale_time) AS day,
               COALESCE(SUM(s.total_amount), 0) AS revenue,
               COUNT(*) AS orders
        FROM sales s
        WHERE {where_clause}
        GROUP BY DATE(s.sale_time)
        ORDER BY day
        """,
        params,
    ).fetchall()

    revenue_by_category = db.execute(
        f"""
        SELECT p.category,
               ROUND(SUM(si.item_total), 2) AS revenue,
               ROUND(SUM(si.weight_grams) / 1000.0, 2) AS sold_kg
        FROM sale_items si
        JOIN products p ON p.id = si.product_id
        JOIN sales s ON s.id = si.sale_id
        WHERE {where_clause}
        GROUP BY p.category
        ORDER BY revenue DESC
        """,
        params,
    ).fetchall()

    revenue_by_location = db.execute(
        """
        SELECT store_location,
               ROUND(SUM(total_amount), 2) AS revenue,
               COUNT(*) AS orders
        FROM sales
        WHERE DATE(sale_time) >= ?
        GROUP BY store_location
        ORDER BY revenue DESC
        """,
        ((date.today() - timedelta(days=max(days - 1, 0))).isoformat(),),
    ).fetchall()

    inventory_turnover = db.execute(
        f"""
        SELECT p.category,
               ROUND(SUM(si.weight_grams) / 1000.0, 2) AS sold_kg,
               ROUND(AVG(COALESCE(i.stock_kg, 0)), 2) AS avg_stock_kg,
               ROUND(
                   CASE
                       WHEN AVG(COALESCE(i.stock_kg, 0)) > 0
                       THEN (SUM(si.weight_grams) / 1000.0) / AVG(COALESCE(i.stock_kg, 0))
                       ELSE 0
                   END,
                   2
               ) AS turnover_ratio
        FROM sale_items si
        JOIN products p ON p.id = si.product_id
        JOIN sales s ON s.id = si.sale_id
        LEFT JOIN inventory i ON i.product_id = p.id
        WHERE {where_clause}
        GROUP BY p.category
        ORDER BY turnover_ratio DESC
        """,
        params,
    ).fetchall()

    summary = db.execute(
        f"""
        SELECT ROUND(COALESCE(SUM(s.total_amount), 0), 2) AS total_revenue,
               COUNT(*) AS total_orders,
               ROUND(COALESCE(AVG(s.total_amount), 0), 2) AS avg_order_value
        FROM sales s
        WHERE {where_clause}
        """,
        params,
    ).fetchone()

    db.close()
    return jsonify(
        {
            "summary": dict(summary),
            "daily_revenue": [dict(row) for row in daily_revenue],
            "revenue_by_category": [
                {**dict(row), "category": present_category(row["category"])}
                for row in revenue_by_category
            ],
            "revenue_by_location": [dict(row) for row in revenue_by_location],
            "inventory_turnover": [
                {**dict(row), "category": present_category(row["category"])}
                for row in inventory_turnover
            ],
            "location_options": STORE_LOCATIONS,
            "date_window_days": days,
        }
    )


@app.route("/api/analytics/dashboard", methods=["GET"])
def analytics_dashboard():
    db = get_db()
    payload = build_dashboard_payload(db)
    db.close()
    return jsonify(payload)


@app.route("/api/analytics/predict", methods=["GET"])
def predict_sales():
    db = get_db()
    rows = db.execute(
        """
        SELECT DATE(sale_time) AS day, SUM(total_amount) AS revenue
        FROM sales
        GROUP BY DATE(sale_time)
        ORDER BY day DESC
        LIMIT 14
        """
    ).fetchall()
    db.close()

    if len(rows) < 3:
        return jsonify(
            {
                "predicted_revenue": 0,
                "predicted_profit": 0,
                "trend": "flat",
                "confidence": "low",
                "avg_daily_revenue": 0,
                "avg_daily_profit": 0,
                "days_analyzed": len(rows),
            }
        )

    revenues = [float(row["revenue"] or 0) for row in reversed(rows)]
    count = len(revenues)
    x_mean = (count - 1) / 2
    y_mean = sum(revenues) / count
    numerator = sum((index - x_mean) * (revenues[index] - y_mean) for index in range(count))
    denominator = sum((index - x_mean) ** 2 for index in range(count)) or 1
    slope = numerator / denominator
    intercept = y_mean - slope * x_mean
    predicted = max(0, intercept + slope * count)

    variance = sum((value - y_mean) ** 2 for value in revenues) / count
    std_dev = variance ** 0.5
    coefficient = (std_dev / y_mean * 100) if y_mean else 100
    confidence = "high" if coefficient < 20 else "medium" if coefficient < 40 else "low"

    return jsonify(
        {
            "predicted_revenue": round(predicted, 2),
            "predicted_profit": round(predicted * 0.70, 2),
            "trend": "up" if slope > 0 else "down",
            "confidence": confidence,
            "avg_daily_revenue": round(y_mean, 2),
            "avg_daily_profit": round(y_mean * 0.70, 2),
            "days_analyzed": count,
        }
    )


@app.route("/api/inventory", methods=["GET"])
def get_inventory():
    db = get_db()
    rows = db.execute(
        """
        SELECT i.*, p.name, p.category, p.price_per_kg, p.expiry_days, p.preparation_date, p.expiry_date
        FROM inventory i
        JOIN products p ON p.id = i.product_id
        WHERE p.is_active = 1
        ORDER BY p.name
        """
    ).fetchall()
    inventory = []
    for row in rows:
        item = dict(row)
        pricing = current_discount_state(item)
        item["days_until_expiry"] = pricing["days_until_expiry"]
        item["expiry_status"] = pricing["expiry_status"]
        item["wastage_risk_score"] = max(0, 100 - pricing["freshness_score"])
        item["is_low"] = float(item["stock_kg"] or 0) <= float(item["low_stock_threshold"] or 0)
        item["category"] = present_category(item["category"])
        inventory.append(item)
    db.close()
    return jsonify(inventory)


@app.route("/api/inventory/<int:product_id>", methods=["PUT"])
def update_stock(product_id):
    data = request.json or {}
    db = get_db()
    db.execute(
        "UPDATE inventory SET stock_kg = ?, updated_at = datetime('now') WHERE product_id = ?",
        (data["stock_kg"], product_id),
    )
    db.commit()
    db.close()
    return jsonify({"success": True})


@app.route("/api/bulk-orders", methods=["GET"])
def get_bulk_orders():
    db = get_db()
    orders = db.execute("SELECT * FROM bulk_orders ORDER BY delivery_date, id DESC").fetchall()
    db.close()
    return jsonify([dict(row) for row in orders])


@app.route("/api/bulk-orders", methods=["POST"])
def create_bulk_order():
    data = request.json or {}
    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO bulk_orders (
            customer_name, customer_phone, event_type, items_json,
            total_amount, advance_paid, delivery_date, status, notes
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """,
        (
            data["customer_name"],
            data.get("customer_phone", ""),
            data.get("event_type", ""),
            json.dumps(data.get("items", [])),
            data.get("total_amount", 0),
            data.get("advance_paid", 0),
            data["delivery_date"],
            data.get("notes", ""),
        ),
    )
    db.commit()
    db.close()
    return jsonify({"success": True, "order_id": cursor.lastrowid}), 201


@app.route("/api/bulk-orders/<int:order_id>", methods=["PUT"])
def update_bulk_order(order_id):
    data = request.json or {}
    db = get_db()
    db.execute("UPDATE bulk_orders SET status = ? WHERE id = ?", (data["status"], order_id))
    db.commit()
    db.close()
    return jsonify({"success": True})


@app.route("/api/customers", methods=["GET"])
def get_customers():
    db = get_db()
    rows = db.execute("SELECT * FROM customers ORDER BY name").fetchall()
    payload = []
    for row in rows:
        customer = dict(row)
        balance = db.execute(
            """
            SELECT COALESCE(SUM(CASE WHEN type = 'debit' THEN amount ELSE -amount END), 0) AS due
            FROM credit_records
            WHERE customer_id = ?
            """,
            (row["id"],),
        ).fetchone()
        customer["pending_due"] = balance["due"]
        payload.append(customer)
    db.close()
    return jsonify(payload)


@app.route("/api/customers", methods=["POST"])
def add_customer():
    data = request.json or {}
    db = get_db()
    cursor = db.execute(
        "INSERT INTO customers (name, phone, address) VALUES (?, ?, ?)",
        (data["name"], data.get("phone", ""), data.get("address", "")),
    )
    db.commit()
    db.close()
    return jsonify({"success": True, "customer_id": cursor.lastrowid}), 201


@app.route("/api/credit/<int:customer_id>", methods=["GET"])
def get_credit(customer_id):
    db = get_db()
    records = db.execute(
        """
        SELECT cr.*, 'SW-' || printf('%05d', cr.sale_id) AS bill_number
        FROM credit_records cr
        WHERE cr.customer_id = ?
        ORDER BY cr.created_at DESC
        """,
        (customer_id,),
    ).fetchall()
    total = db.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN type = 'debit' THEN amount ELSE -amount END), 0) AS due
        FROM credit_records
        WHERE customer_id = ?
        """,
        (customer_id,),
    ).fetchone()
    loyalty = db.execute(
        """
        SELECT COALESCE(SUM(points_earned - points_redeemed), 0) AS net_points
        FROM loyalty_transactions
        WHERE customer_id = ?
        """,
        (customer_id,),
    ).fetchone()
    db.close()
    return jsonify(
        {
            "records": [dict(row) for row in records],
            "total_due": total["due"],
            "net_points": loyalty["net_points"],
        }
    )


@app.route("/api/credit/payment", methods=["POST"])
def record_payment():
    data = request.json or {}
    db = get_db()
    db.execute(
        """
        INSERT INTO credit_records (customer_id, amount, type, note)
        VALUES (?, ?, 'credit', ?)
        """,
        (data["customer_id"], data["amount"], data.get("note", "Payment received")),
    )
    db.commit()
    db.close()
    return jsonify({"success": True})


@app.route("/api/blog/posts", methods=["GET"])
def blog_posts():
    db = get_db()
    rows = db.execute(
        """
        SELECT id, title, slug, summary, category, content, tags, created_at
        FROM blog_posts
        WHERE is_published = 1
        ORDER BY created_at DESC, id DESC
        """
    ).fetchall()
    db.close()
    return jsonify([dict(row) for row in rows])


@app.route("/api/gift-box/quote", methods=["POST"])
def gift_box_quote():
    data = request.json or {}
    items = data.get("items", [])
    if not items:
        return jsonify({"error": "No gift box items selected"}), 400

    db = get_db()
    total = 0.0
    normalized_items = []
    for item in items:
        product = db.execute("SELECT * FROM products WHERE id = ?", (item["product_id"],)).fetchone()
        if not product:
            continue
        pricing = current_discount_state(dict(product))
        grams = float(item.get("weight_grams", 250))
        item_total = round((grams / 1000.0) * pricing["discounted_price"], 2)
        total += item_total
        normalized_items.append(
            {
                "product_id": product["id"],
                "name": product["name"],
                "weight_grams": grams,
                "price_per_kg": pricing["discounted_price"],
                "item_total": item_total,
            }
        )

    packaging_fee = 120 if normalized_items else 0
    grand_total = round(total + packaging_fee, 2)
    db.close()
    return jsonify(
        {
            "items": normalized_items,
            "subtotal": round(total, 2),
            "packaging_fee": packaging_fee,
            "grand_total": grand_total,
            "message": "Custom gift box ready for festive packing",
        }
    )


@app.route("/api/seed", methods=["POST"])
def seed_data():
    db = get_db()
    today = date.today()
    db.execute("DELETE FROM sale_items")
    db.execute("DELETE FROM sales")
    db.execute("DELETE FROM inventory")
    db.execute("DELETE FROM products")
    db.execute("DELETE FROM customers")
    db.execute("DELETE FROM credit_records")
    db.execute("DELETE FROM loyalty_transactions")

    products = [
        ("Ladoo", 640, "Sweets", 7, today.isoformat(), "Ghee-rich festive laddoo"),
        ("Milk Cake", 720, "Sweets", 5, (today - timedelta(days=1)).isoformat(), "Soft milk cake"),
        ("Mysore Pak", 760, "Sweets", 6, (today - timedelta(days=2)).isoformat(), "Traditional ghee sweet"),
        ("Jangiri", 380, "Sweets", 2, today.isoformat(), "Fresh syrup sweet"),
        ("Mixture", 320, "Snacks", 20, (today - timedelta(days=5)).isoformat(), "Crunchy tea-time mixture"),
        ("Murukku", 300, "Snacks", 25, (today - timedelta(days=6)).isoformat(), "Crisp spiral snack"),
        ("Butter Biscuit", 260, "Bakery", 10, (today - timedelta(days=3)).isoformat(), "Bakery tea biscuit"),
        ("Plum Cake", 540, "Bakery", 4, (today - timedelta(days=1)).isoformat(), "Moist bakery cake"),
    ]

    product_ids = []
    for item in products:
        cursor = db.execute(
            """
            INSERT INTO products (name, price_per_kg, category, expiry_days, preparation_date, description)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            item,
        )
        product_id = cursor.lastrowid
        product_ids.append(product_id)
        db.execute(
            """
            INSERT INTO inventory (product_id, stock_kg, low_stock_threshold)
            VALUES (?, ?, ?)
            """,
            (product_id, round(3 + (product_id % 4) * 1.5, 1), 1.0),
        )
        sync_product_expiry_fields(db, product_id)

    customer_ids = []
    for customer in [
        ("Priya", "9000000001", "Arni Bazaar"),
        ("Saravanan", "9000000002", "Thiruvannamalai Temple Road"),
        ("Lakshmi", "9000000003", "Arni"),
    ]:
        cursor = db.execute(
            "INSERT INTO customers (name, phone, address, loyalty_points) VALUES (?, ?, ?, ?)",
            (customer[0], customer[1], customer[2], 0),
        )
        customer_ids.append(cursor.lastrowid)

    recipe_pairs = [
        (product_ids[0], product_ids[1]),
        (product_ids[0], product_ids[4]),
        (product_ids[2], product_ids[6]),
        (product_ids[3], product_ids[5]),
    ]

    sale_counter = 0
    for day_offset in range(14):
        sale_day = today - timedelta(days=day_offset)
        for hour in [10, 12, 17, 19]:
            customer_index = (sale_counter + hour) % len(customer_ids)
            location = STORE_LOCATIONS[(sale_counter + day_offset) % len(STORE_LOCATIONS)]
            pair = recipe_pairs[(sale_counter + day_offset) % len(recipe_pairs)]
            items = list(pair)
            if sale_counter % 3 == 0:
                items.append(product_ids[7])
            total_amount = 0.0
            cursor = db.execute(
                """
                INSERT INTO sales (
                    customer_name, customer_phone, total_amount, payment_method, is_credit,
                    sale_time, store_location, order_channel
                )
                VALUES (?, ?, ?, 'upi', 0, ?, ?, 'shop')
                """,
                (
                    ["Priya", "Saravanan", "Lakshmi"][customer_index],
                    ["9000000001", "9000000002", "9000000003"][customer_index],
                    0,
                    f"{sale_day.isoformat()} {hour:02d}:15:00",
                    location,
                ),
            )
            sale_id = cursor.lastrowid
            for product_id in items:
                product = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
                pricing = current_discount_state(dict(product), datetime.combine(sale_day, datetime.min.time()))
                grams = 500 if product["category"] != "Bakery" else 250
                item_total = round((grams / 1000.0) * pricing["discounted_price"], 2)
                total_amount += item_total
                db.execute(
                    """
                    INSERT INTO sale_items (sale_id, product_id, weight_grams, price_per_kg, item_total)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (sale_id, product_id, grams, pricing["discounted_price"], item_total),
                )
            db.execute("UPDATE sales SET total_amount = ? WHERE id = ?", (round(total_amount, 2), sale_id))
            award_loyalty_points(db, customer_ids[customer_index], sale_id, total_amount)
            sale_counter += 1

    db.commit()
    db.close()
    run_expiry_discount_engine()
    return jsonify({"success": True, "message": "Sample Paary data loaded"})


def main():
    init_db()
    if len(sys.argv) > 1 and sys.argv[1] == "run-discount-job":
        result = run_expiry_discount_engine()
        print(json.dumps(result, indent=2))
        return
    print("Paary Sweets service running at http://localhost:5000")
    print("Admin token:", ADMIN_TOKEN)
    app.run(host="0.0.0.0", port=5000, debug=True)


if __name__ == "__main__":
    main()
