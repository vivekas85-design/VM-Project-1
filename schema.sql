-- VM Wholesale database layout. Created automatically the first time the app runs.

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    phone           TEXT,
    job             TEXT NOT NULL DEFAULT 'salesman',   -- salesman, driver, staff, manager
    salary          REAL NOT NULL DEFAULT 0,
    commission_pct  REAL NOT NULL DEFAULT 0,
    id_number       TEXT,                               -- Iqama / national ID
    join_date       TEXT,
    active          INTEGER NOT NULL DEFAULT 1,
    note            TEXT
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'salesman',     -- admin or salesman
    employee_id   INTEGER REFERENCES employees(id)
);

CREATE TABLE IF NOT EXISTS products (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sku           TEXT,
    name          TEXT NOT NULL,
    unit          TEXT NOT NULL DEFAULT 'pcs',
    buy_price     REAL NOT NULL DEFAULT 0,
    sell_price    REAL NOT NULL DEFAULT 0,
    reorder_level REAL NOT NULL DEFAULT 0,
    note          TEXT
);

-- Every change to stock is one row here. Current balance = sum of qty.
CREATE TABLE IF NOT EXISTS stock_moves (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    qty         REAL NOT NULL,              -- positive = in, negative = out
    kind        TEXT NOT NULL,              -- purchase, sale, adjust_in, adjust_out, return_in
    ref         TEXT,
    note        TEXT
);

CREATE TABLE IF NOT EXISTS vendors (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL,
    phone    TEXT,
    address  TEXT,
    vat_no   TEXT,
    note     TEXT
);

CREATE TABLE IF NOT EXISTS customers (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL,
    phone    TEXT,
    address  TEXT,
    vat_no   TEXT,
    points   INTEGER NOT NULL DEFAULT 0,
    note     TEXT
);

CREATE TABLE IF NOT EXISTS purchases (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    vendor_id   INTEGER NOT NULL REFERENCES vendors(id),
    invoice_no  TEXT,
    subtotal    REAL NOT NULL,
    discount    REAL NOT NULL DEFAULT 0,
    vat         REAL NOT NULL,
    total       REAL NOT NULL,
    note        TEXT
);

CREATE TABLE IF NOT EXISTS purchase_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id  INTEGER NOT NULL REFERENCES purchases(id),
    product_id   INTEGER NOT NULL REFERENCES products(id),
    qty          REAL NOT NULL,
    price        REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS preorders (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    date           TEXT NOT NULL,
    customer_id    INTEGER NOT NULL REFERENCES customers(id),
    salesman_id    INTEGER REFERENCES employees(id),
    expected_date  TEXT,
    status         TEXT NOT NULL DEFAULT 'open',   -- open, done, cancelled
    deposit        REAL NOT NULL DEFAULT 0,
    note           TEXT
);

CREATE TABLE IF NOT EXISTS preorder_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    preorder_id  INTEGER NOT NULL REFERENCES preorders(id),
    product_id   INTEGER NOT NULL REFERENCES products(id),
    qty          REAL NOT NULL,
    price        REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    date             TEXT NOT NULL,
    customer_id      INTEGER NOT NULL REFERENCES customers(id),
    salesman_id      INTEGER REFERENCES employees(id),
    preorder_id      INTEGER REFERENCES preorders(id),
    subtotal         REAL NOT NULL,      -- after line discounts, before invoice discount
    line_discount    REAL NOT NULL DEFAULT 0,
    discount         REAL NOT NULL DEFAULT 0,   -- invoice-level discount amount
    points_redeemed  INTEGER NOT NULL DEFAULT 0,
    points_discount  REAL NOT NULL DEFAULT 0,
    vat              REAL NOT NULL,
    total            REAL NOT NULL,
    cost             REAL NOT NULL DEFAULT 0,   -- buy cost of the goods, for profit
    points_earned    INTEGER NOT NULL DEFAULT 0,
    note             TEXT
);

CREATE TABLE IF NOT EXISTS sale_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id       INTEGER NOT NULL REFERENCES sales(id),
    product_id    INTEGER NOT NULL REFERENCES products(id),
    qty           REAL NOT NULL,
    price         REAL NOT NULL,
    discount_pct  REAL NOT NULL DEFAULT 0,
    cost_price    REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS points_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    date         TEXT NOT NULL,
    customer_id  INTEGER NOT NULL REFERENCES customers(id),
    points       INTEGER NOT NULL,          -- positive = earned, negative = used
    reason       TEXT,
    sale_id      INTEGER REFERENCES sales(id)
);

CREATE TABLE IF NOT EXISTS deliveries (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id       INTEGER NOT NULL REFERENCES sales(id),
    driver_id     INTEGER REFERENCES employees(id),
    address       TEXT,
    scheduled     TEXT,
    status        TEXT NOT NULL DEFAULT 'pending',  -- pending, on_the_way, delivered, failed
    delivered_at  TEXT,
    fee           REAL NOT NULL DEFAULT 0,
    note          TEXT
);

-- Money in and out. Customer and vendor balances are worked out from this.
CREATE TABLE IF NOT EXISTS payments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    date         TEXT NOT NULL,
    kind         TEXT NOT NULL,   -- customer_receipt, vendor_payment, expense, salary, other_income
    customer_id  INTEGER REFERENCES customers(id),
    vendor_id    INTEGER REFERENCES vendors(id),
    employee_id  INTEGER REFERENCES employees(id),
    amount       REAL NOT NULL,
    method       TEXT NOT NULL DEFAULT 'cash',   -- cash, bank, card
    category     TEXT,
    ref          TEXT,
    note         TEXT
);

CREATE TABLE IF NOT EXISTS attendance (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id  INTEGER NOT NULL REFERENCES employees(id),
    date         TEXT NOT NULL,
    status       TEXT NOT NULL,     -- present, absent, leave, half
    UNIQUE(employee_id, date)
);

CREATE INDEX IF NOT EXISTS ix_moves_product ON stock_moves(product_id);
CREATE INDEX IF NOT EXISTS ix_sales_date ON sales(date);
CREATE INDEX IF NOT EXISTS ix_payments_date ON payments(date);
