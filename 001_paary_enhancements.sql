ALTER TABLE products ADD COLUMN expiry_date TEXT;
ALTER TABLE products ADD COLUMN discount_active INTEGER DEFAULT 0;
ALTER TABLE products ADD COLUMN discounted_price REAL;
ALTER TABLE products ADD COLUMN offer_tag TEXT DEFAULT '';

ALTER TABLE sales ADD COLUMN store_location TEXT DEFAULT 'Arni';
ALTER TABLE sales ADD COLUMN order_channel TEXT DEFAULT 'shop';

ALTER TABLE customers ADD COLUMN loyalty_points INTEGER DEFAULT 0;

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
);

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
);

CREATE TABLE IF NOT EXISTS gift_box_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_name TEXT DEFAULT '',
    customer_phone TEXT DEFAULT '',
    store_location TEXT DEFAULT 'Arni',
    total_amount REAL DEFAULT 0,
    items_json TEXT DEFAULT '[]',
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_sales_store_location ON sales(store_location);
CREATE INDEX IF NOT EXISTS idx_products_expiry_date ON products(expiry_date);
