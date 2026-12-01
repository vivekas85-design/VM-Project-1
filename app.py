"""VM Wholesale: a small business management system.

Run it with:   python app.py
Then open:     http://localhost:5000   (first login: admin / admin)
"""
import math
import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, Response, abort, flash, g, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("VM_DATA_DIR", os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "business.db")

DEFAULT_SETTINGS = {
    "company_name": "My Trading Co.",
    "company_vat_no": "",
    "currency": "SAR",
    "vat_rate": "15",            # percent
    "points_per_amount": "10",   # customer earns 1 point for every 10 SAR of invoice total
    "point_value": "0.10",       # 1 point is worth 0.10 SAR when redeemed (100 points = 10 SAR)
    "min_redeem_points": "0",    # customer must have at least this many points to use them
    "walkin_points": "0",        # 1 = walk-in customer also earns points
    "company_name_ar": "",
    "company_cr": "",            # commercial registration number
    "company_address": "",
    "company_phone": "",
    "company_email": "",
    "invoice_title": "Tax Invoice",
    "invoice_footer": "Thank you for your business.",
    "allow_negative_stock": "0", # 1 = allow selling more than the stock balance
    "show_qr": "1",              # ZATCA QR code on invoices
}

# What each permission lets a user do. Admins can do everything.
PERMS = [
    ("sales", "Make sales and pre-orders"),
    ("all_sales", "See every salesman's sales (not only their own)"),
    ("customers", "Add and edit customers"),
    ("deliveries", "Manage deliveries"),
    ("products", "Add and edit products and prices"),
    ("stock_adjust", "Manual stock in / out"),
    ("purchases", "Purchases and vendors"),
    ("accounts", "Accounts: payments, expenses, balances"),
    ("cancel", "Cancel invoices and purchases, delete entries"),
    ("hr", "Employees, attendance and payroll"),
    ("reports", "Sales and points reports"),
    ("finance_reports", "Profit, discounts and stock value"),
    ("settings", "Users and settings"),
]
ROLE_PRESETS = {
    "admin": [p for p, _ in PERMS],
    "manager": ["sales", "all_sales", "customers", "deliveries", "products", "stock_adjust", "purchases",
                "accounts", "cancel", "hr", "reports", "finance_reports"],
    "accountant": ["all_sales", "accounts", "purchases", "reports", "finance_reports"],
    "storekeeper": ["products", "stock_adjust", "purchases", "deliveries"],
    "salesman": ["sales", "customers", "reports"],
    "driver": ["deliveries"],
}

app = Flask(__name__)


def _secret_key():
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, "secret.key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app.secret_key = os.environ.get("VM_SECRET") or _secret_key()


# ---------------------------------------------------------------- database

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    with open(os.path.join(BASE_DIR, "schema.sql")) as f:
        db.executescript(f.read())
    for k, v in DEFAULT_SETTINGS.items():
        db.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    # Upgrade older databases: add new columns if they are missing.
    cols = {r[1] for r in db.execute("PRAGMA table_info(users)")}
    for col, ddl in (("full_name", "TEXT"), ("perms", "TEXT"), ("active", "INTEGER NOT NULL DEFAULT 1")):
        if col not in cols:
            db.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
    for role, perms in ROLE_PRESETS.items():
        db.execute("UPDATE users SET perms = ? WHERE perms IS NULL AND role = ?", (",".join(perms), role))
    if not db.execute("SELECT 1 FROM users").fetchone():
        db.execute("INSERT INTO users(username, password_hash, role, full_name, perms) VALUES (?, ?, 'admin', ?, ?)",
                   ("admin", generate_password_hash("admin"), "Owner", ",".join(ROLE_PRESETS["admin"])))
    # Walk-in customer for cash sales with no name.
    if not db.execute("SELECT 1 FROM customers WHERE id = 1").fetchone():
        db.execute("INSERT INTO customers(id, name, note) VALUES (1, 'Walk-in customer', 'Cash sales')")
    db.commit()
    db.close()


def q(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def scalar(sql, args=()):
    row = get_db().execute(sql, args).fetchone()
    return (row[0] if row and row[0] is not None else 0)


def setting(key):
    row = q("SELECT value FROM settings WHERE key = ?", (key,), one=True)
    return row["value"] if row else DEFAULT_SETTINGS.get(key, "")


def fnum(value, default=0.0):
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def today():
    return date.today().isoformat()


def stock_of(product_id):
    return scalar("SELECT SUM(qty) FROM stock_moves WHERE product_id = ?", (product_id,))


# ---------------------------------------------------------------- login

def current_user():
    if "uid" not in session:
        return None
    if "user" not in g:
        g.user = q("SELECT * FROM users WHERE id = ?", (session["uid"],), one=True)
    return g.user


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not current_user():
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


def can(*perms):
    """True if the logged-in user has any of these permissions."""
    u = current_user()
    if not u:
        return False
    if u["role"] == "admin":
        return True
    have = set((u["perms"] or "").split(","))
    return any(p in have for p in perms)


def need(*perms):
    def deco(view):
        @wraps(view)
        @login_required
        def wrapped(*a, **kw):
            if not can(*perms):
                abort(403)
            return view(*a, **kw)
        return wrapped
    return deco


def is_admin():
    u = current_user()
    return bool(u and u["role"] == "admin")


def my_employee_id():
    return current_user()["employee_id"] or -1


@app.errorhandler(403)
def forbidden(_e):
    return render_template("message.html", title="No access",
                           text="Your user does not have permission for this page. Ask the owner to give you access in Users."), 403


@app.errorhandler(404)
def not_found(_e):
    return render_template("message.html", title="Not found", text="This page or record does not exist."), 404


@app.context_processor
def inject_globals():
    return {"user": current_user(), "is_admin": is_admin(), "can": can, "setting": setting,
            "today": today(), "has_logo": bool(logo_path())}


def logo_path():
    for ext in ("png", "jpg", "jpeg", "webp", "gif"):
        path = os.path.join(DATA_DIR, "logo." + ext)
        if os.path.exists(path):
            return path
    return None


@app.route("/logo")
def logo():
    path = logo_path() or abort(404)
    return send_file(path, max_age=60)


@app.template_filter("money")
def money(value):
    return f"{fnum(value):,.2f}"


@app.template_filter("qty")
def qty_filter(value):
    v = fnum(value)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = q("SELECT * FROM users WHERE username = ?", (request.form["username"].strip(),), one=True)
        if u and not u["active"]:
            flash("This user is switched off. Ask the owner.", "error")
        elif u and check_password_hash(u["password_hash"], request.form["password"]):
            session.clear()
            session["uid"] = u["id"]
            return redirect(request.args.get("next") or url_for("dashboard"))
        flash("Wrong username or password.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        u = current_user()
        new = request.form.get("new", "")
        if not check_password_hash(u["password_hash"], request.form["old"]):
            flash("Current password is wrong.", "error")
        elif new and len(new) < 4:
            flash("New password must be at least 4 characters.", "error")
        else:
            db = get_db()
            db.execute("UPDATE users SET full_name = ? WHERE id = ?", (request.form.get("full_name", "").strip(), u["id"]))
            if new:
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), u["id"]))
            db.commit()
            flash("Profile saved." + (" Password changed." if new else ""), "ok")
            return redirect(url_for("dashboard"))
    return render_template("password.html")


# ---------------------------------------------------------------- dashboard

@app.route("/")
@login_required
def dashboard():
    t = today()
    month = t[:7]
    own = "" if can("all_sales") else " AND salesman_id = %d" % my_employee_id()
    stats = {
        "sales_today": scalar("SELECT SUM(total) FROM sales WHERE date = ?" + own, (t,)),
        "sales_month": scalar("SELECT SUM(total) FROM sales WHERE substr(date,1,7) = ?" + own, (month,)),
        "invoices_today": scalar("SELECT COUNT(*) FROM sales WHERE date = ?" + own, (t,)),
        "open_preorders": scalar("SELECT COUNT(*) FROM preorders WHERE status = 'open'" + own),
        "pending_deliveries": scalar("SELECT COUNT(*) FROM deliveries WHERE status IN ('pending','on_the_way')"),
    }
    low_stock = q("""SELECT p.*, COALESCE(SUM(m.qty),0) AS balance FROM products p
                     LEFT JOIN stock_moves m ON m.product_id = p.id GROUP BY p.id
                     HAVING balance <= p.reorder_level ORDER BY balance LIMIT 10""")
    recent = q("""SELECT s.*, c.name AS customer, e.name AS salesman FROM sales s
                  JOIN customers c ON c.id = s.customer_id LEFT JOIN employees e ON e.id = s.salesman_id
                  WHERE 1=1""" + own.replace("salesman_id", "s.salesman_id") + " ORDER BY s.id DESC LIMIT 8")
    days = []
    for i in range(6, -1, -1):
        d = (date.today() - timedelta(days=i)).isoformat()
        days.append({"date": d, "label": (date.today() - timedelta(days=i)).strftime("%a"),
                     "total": scalar("SELECT SUM(total) FROM sales WHERE date = ?" + own, (d,))})
    peak = max([x["total"] for x in days] + [1])
    for x in days:
        x["pct"] = round(x["total"] / peak * 100)
    if can("accounts"):
        stats["receivable"] = sum(r["balance"] for r in customer_balances() if r["balance"] > 0)
        stats["payable"] = sum(r["balance"] for r in vendor_balances() if r["balance"] > 0)
    return render_template("dashboard.html", stats=stats, low_stock=low_stock, recent=recent, days=days)


# ---------------------------------------------------------------- simple lists (CRUD)

ENTITIES = {
    "products": {
        "title": "Products", "single": "Product", "view": None, "edit": ("products",),
        "fields": [("sku", "Code / SKU", "text"), ("name", "Name", "text*"), ("unit", "Unit (pcs, box, carton, kg)", "text"),
                   ("buy_price", "Buy price", "number"), ("sell_price", "Sell price", "number"),
                   ("reorder_level", "Warn me when stock falls to", "number"), ("note", "Note", "text")],
    },
    "vendors": {
        "title": "Vendors", "single": "Vendor", "view": ("purchases", "accounts"), "edit": ("purchases",),
        "fields": [("name", "Name", "text*"), ("phone", "Phone", "text"), ("address", "Address", "text"),
                   ("vat_no", "VAT number", "text"), ("note", "Note", "text")],
    },
    "customers": {
        "title": "Customers", "single": "Customer", "view": ("sales", "customers", "accounts"), "edit": ("sales", "customers"),
        "fields": [("name", "Name", "text*"), ("phone", "Phone", "text"), ("address", "Address", "text"),
                   ("vat_no", "VAT number", "text"), ("note", "Note", "text")],
    },
    "employees": {
        "title": "Employees", "single": "Employee", "view": ("hr",), "edit": ("hr",),
        "fields": [("name", "Name", "text*"), ("phone", "Phone", "text"),
                   ("job", "Job", "select:salesman,driver,staff,manager"),
                   ("salary", "Monthly salary", "number"), ("commission_pct", "Sales commission %", "number"),
                   ("id_number", "Iqama / ID number", "text"), ("join_date", "Join date", "date"),
                   ("active", "Active", "select:1=Yes,0=No"), ("note", "Note", "text")],
    },
}


def entity_or_404(name, editing=False):
    ent = ENTITIES.get(name) or abort(404)
    if ent["view"] and not can(*ent["view"]):
        abort(403)
    if editing and not can(*ent["edit"]):
        abort(403)
    return ent


@app.route("/m/<name>")
@login_required
def entity_list(name):
    ent = entity_or_404(name)
    search = request.args.get("s", "").strip()
    sql, args = f"SELECT * FROM {name}", ()
    if search:
        sql += " WHERE name LIKE ?" + (" OR sku LIKE ?" if name == "products" else "") + (" OR phone LIKE ?" if name != "products" else "")
        args = ("%" + search + "%", "%" + search + "%")
    rows = q(sql + " ORDER BY name", args)
    extra = {}
    if name == "products":
        extra = {r["product_id"]: r["bal"] for r in q("SELECT product_id, SUM(qty) bal FROM stock_moves GROUP BY product_id")}
    elif name == "customers" and can("accounts"):
        extra = {r["id"]: r["balance"] for r in customer_balances()}
    elif name == "vendors":
        extra = {r["id"]: r["balance"] for r in vendor_balances()}
    return render_template("entity_list.html", name=name, ent=ent, rows=rows, extra=extra, search=search,
                           can_edit=can(*ent["edit"]))


@app.route("/m/<name>/new", methods=["GET", "POST"])
@app.route("/m/<name>/<int:rid>", methods=["GET", "POST"])
@login_required
def entity_form(name, rid=None):
    ent = entity_or_404(name, editing=True)
    row = q(f"SELECT * FROM {name} WHERE id = ?", (rid,), one=True) if rid else None
    if rid and not row:
        abort(404)
    if request.method == "POST":
        values = {}
        for field, label, ftype in ent["fields"]:
            v = request.form.get(field, "").strip()
            if ftype.endswith("*") and not v:
                flash(f"{label} is required.", "error")
                return render_template("entity_form.html", name=name, ent=ent, row=request.form, rid=rid)
            values[field] = fnum(v) if ftype == "number" else v
        if name == "products" and not values.get("unit"):
            values["unit"] = "pcs"
        db = get_db()
        cols = list(values)
        if rid:
            db.execute(f"UPDATE {name} SET " + ", ".join(c + " = ?" for c in cols) + " WHERE id = ?",
                       [values[c] for c in cols] + [rid])
        else:
            db.execute(f"INSERT INTO {name} (" + ", ".join(cols) + ") VALUES (" + ", ".join("?" * len(cols)) + ")",
                       [values[c] for c in cols])
        db.commit()
        flash(f"{ent['single']} saved.", "ok")
        return redirect(url_for("entity_list", name=name))
    return render_template("entity_form.html", name=name, ent=ent, row=row, rid=rid)


# ---------------------------------------------------------------- stock

@app.route("/stock")
@login_required
def stock():
    rows = q("""SELECT p.*,
                  COALESCE(SUM(CASE WHEN m.qty > 0 THEN m.qty END), 0) AS qty_in,
                  COALESCE(-SUM(CASE WHEN m.qty < 0 THEN m.qty END), 0) AS qty_out,
                  COALESCE(SUM(m.qty), 0) AS balance
                FROM products p LEFT JOIN stock_moves m ON m.product_id = p.id
                GROUP BY p.id ORDER BY p.name""")
    value = sum(r["balance"] * r["buy_price"] for r in rows if r["balance"] > 0)
    if request.args.get("csv"):
        return csv_response("stock.csv", ["Code", "Product", "Unit", "Total in", "Total out", "Balance"],
                            [[r["sku"] or "", r["name"], r["unit"], r["qty_in"], r["qty_out"], r["balance"]] for r in rows])
    return render_template("stock.html", rows=rows, value=value)


@app.route("/stock/<int:pid>")
@login_required
def stock_card(pid):
    product = q("SELECT * FROM products WHERE id = ?", (pid,), one=True) or abort(404)
    moves = q("SELECT * FROM stock_moves WHERE product_id = ? ORDER BY date, id", (pid,))
    running, out = 0, []
    for m in moves:
        running += m["qty"]
        out.append({**dict(m), "running": running})
    return render_template("stock_card.html", product=product, moves=out)


@app.route("/stock/adjust", methods=["GET", "POST"])
@need("stock_adjust")
def stock_adjust():
    if request.method == "POST":
        pid = int(request.form["product_id"])
        amount = fnum(request.form["qty"])
        kind = request.form["kind"]
        if amount <= 0 or kind not in ("adjust_in", "adjust_out", "return_in"):
            flash("Enter a quantity above zero.", "error")
        else:
            signed = -amount if kind == "adjust_out" else amount
            db = get_db()
            db.execute("INSERT INTO stock_moves(date, product_id, qty, kind, ref, note) VALUES (?,?,?,?,?,?)",
                       (request.form.get("date") or today(), pid, signed, kind, "manual", request.form.get("note", "")))
            db.commit()
            flash("Stock updated.", "ok")
            return redirect(url_for("stock"))
    return render_template("stock_adjust.html", products=q("SELECT * FROM products ORDER BY name"))


# ---------------------------------------------------------------- line-item helpers

def read_lines(with_discount=False):
    """Read product lines from an invoice form. Returns list of dicts."""
    pids = request.form.getlist("product_id")
    qtys = request.form.getlist("qty")
    prices = request.form.getlist("price")
    discs = request.form.getlist("disc") if with_discount else []
    lines = []
    for i, pid in enumerate(pids):
        if not pid:
            continue
        qv = fnum(qtys[i] if i < len(qtys) else 0)
        if qv <= 0:
            continue
        lines.append({"product_id": int(pid), "qty": qv,
                      "price": fnum(prices[i] if i < len(prices) else 0),
                      "disc": min(max(fnum(discs[i]) if i < len(discs) else 0, 0), 100)})
    return lines


def products_for_form():
    return q("""SELECT p.*, COALESCE(SUM(m.qty),0) AS balance FROM products p
                LEFT JOIN stock_moves m ON m.product_id = p.id GROUP BY p.id ORDER BY p.name""")


# ---------------------------------------------------------------- purchases

@app.route("/purchases")
@need("purchases")
def purchases():
    rows = q("""SELECT p.*, v.name AS vendor FROM purchases p JOIN vendors v ON v.id = p.vendor_id
                ORDER BY p.date DESC, p.id DESC""")
    return render_template("purchases.html", rows=rows)


@app.route("/purchases/new", methods=["GET", "POST"])
@need("purchases")
def purchase_new():
    vendors = q("SELECT * FROM vendors ORDER BY name")
    lines = []
    if request.method == "POST":
        lines = read_lines()
        if not request.form.get("vendor_id") or not lines:
            flash("Choose a vendor and add at least one product.", "error")
        else:
            vat_rate = fnum(setting("vat_rate"))
            subtotal = sum(l["qty"] * l["price"] for l in lines)
            discount = min(fnum(request.form.get("discount")), subtotal)
            vat = round((subtotal - discount) * vat_rate / 100, 2)
            total = round(subtotal - discount + vat, 2)
            d = request.form.get("date") or today()
            db = get_db()
            cur = db.execute("""INSERT INTO purchases(date, vendor_id, invoice_no, subtotal, discount, vat, total, note)
                                VALUES (?,?,?,?,?,?,?,?)""",
                             (d, int(request.form["vendor_id"]), request.form.get("invoice_no", ""),
                              subtotal, discount, vat, total, request.form.get("note", "")))
            pid = cur.lastrowid
            for l in lines:
                db.execute("INSERT INTO purchase_items(purchase_id, product_id, qty, price) VALUES (?,?,?,?)",
                           (pid, l["product_id"], l["qty"], l["price"]))
                db.execute("INSERT INTO stock_moves(date, product_id, qty, kind, ref) VALUES (?,?,?,?,?)",
                           (d, l["product_id"], l["qty"], "purchase", f"PUR-{pid}"))
                if request.form.get("update_cost"):
                    db.execute("UPDATE products SET buy_price = ? WHERE id = ?", (l["price"], l["product_id"]))
            paid = min(fnum(request.form.get("paid")), total)
            if paid > 0:
                db.execute("""INSERT INTO payments(date, kind, vendor_id, amount, method, ref)
                              VALUES (?, 'vendor_payment', ?, ?, ?, ?)""",
                           (d, int(request.form["vendor_id"]), paid, request.form.get("method", "cash"), f"PUR-{pid}"))
            db.commit()
            flash(f"Purchase PUR-{pid} saved and stock added.", "ok")
            return redirect(url_for("purchase_view", pid=pid))
    return render_template("purchase_form.html", vendors=vendors, products=products_for_form(), prefill=lines)


@app.route("/purchases/<int:pid>")
@need("purchases", "accounts")
def purchase_view(pid):
    p = q("""SELECT p.*, v.name AS vendor, v.vat_no AS vendor_vat FROM purchases p
             JOIN vendors v ON v.id = p.vendor_id WHERE p.id = ?""", (pid,), one=True) or abort(404)
    items = q("""SELECT i.*, pr.name, pr.unit FROM purchase_items i JOIN products pr ON pr.id = i.product_id
                 WHERE i.purchase_id = ?""", (pid,))
    paid = scalar("SELECT SUM(amount) FROM payments WHERE ref = ? AND kind = 'vendor_payment'", (f"PUR-{pid}",))
    pays = q("SELECT * FROM payments WHERE ref = ? AND kind = 'vendor_payment' ORDER BY date, id", (f"PUR-{pid}",))
    return render_template("purchase_view.html", p=p, items=items, paid=paid, pays=pays)


# ---------------------------------------------------------------- sales

def salesmen():
    return q("SELECT * FROM employees WHERE active = 1 AND job IN ('salesman','manager') ORDER BY name")


@app.route("/sales")
@need("sales", "all_sales")
def sales():
    args, where = [], ["1=1"]
    if not can("all_sales"):
        where.append("s.salesman_id = ?")
        args.append(current_user()["employee_id"] or -1)
    if request.args.get("from"):
        where.append("s.date >= ?"); args.append(request.args["from"])
    if request.args.get("to"):
        where.append("s.date <= ?"); args.append(request.args["to"])
    if request.args.get("salesman") and can("all_sales"):
        where.append("s.salesman_id = ?"); args.append(int(request.args["salesman"]))
    if request.args.get("customer"):
        where.append("s.customer_id = ?"); args.append(int(request.args["customer"]))
    rows = q(f"""SELECT s.*, c.name AS customer, e.name AS salesman,
                   COALESCE((SELECT SUM(amount) FROM payments WHERE kind='customer_receipt' AND ref = 'INV-' || s.id), 0) AS paid
                 FROM sales s JOIN customers c ON c.id = s.customer_id LEFT JOIN employees e ON e.id = s.salesman_id
                 WHERE {' AND '.join(where)} ORDER BY s.date DESC, s.id DESC LIMIT 2000""", args)
    status = request.args.get("status")
    if status == "unpaid":
        rows = [r for r in rows if r["total"] - r["paid"] > 0.005]
    elif status == "paid":
        rows = [r for r in rows if r["total"] - r["paid"] <= 0.005]
    if request.args.get("csv"):
        return csv_response("sales.csv", ["Invoice", "Date", "Customer", "Salesman", "Discount", "VAT", "Total", "Paid", "Due"],
                            [[f"INV-{r['id']}", r["date"], r["customer"], r["salesman"] or "",
                              round(r["line_discount"] + r["discount"] + r["points_discount"], 2), r["vat"], r["total"],
                              r["paid"], round(r["total"] - r["paid"], 2)] for r in rows])
    return render_template("sales.html", rows=rows, salesmen=salesmen(),
                           customers=q("SELECT id, name FROM customers ORDER BY name"))


@app.route("/sales/new", methods=["GET", "POST"])
@need("sales")
def sale_new():
    preorder = None
    prefill = []
    if request.values.get("preorder_id"):
        preorder = q("SELECT * FROM preorders WHERE id = ? AND status = 'open'",
                     (int(request.values["preorder_id"]),), one=True)
        if preorder:
            prefill = [{"product_id": r["product_id"], "qty": r["qty"], "price": r["price"], "disc": 0}
                       for r in q("SELECT * FROM preorder_items WHERE preorder_id = ?", (preorder["id"],))]

    if request.method == "POST":
        lines = read_lines(with_discount=True)
        customer_id = int(request.form.get("customer_id") or 1)
        customer = q("SELECT * FROM customers WHERE id = ?", (customer_id,), one=True)
        salesman_id = request.form.get("salesman_id") or None
        if not can("all_sales"):
            salesman_id = current_user()["employee_id"]
        error = None
        if not lines:
            error = "Add at least one product."
        # Stock check: total requested per product must be available.
        wanted = {}
        for l in lines:
            wanted[l["product_id"]] = wanted.get(l["product_id"], 0) + l["qty"]
        for pid, wanted_qty in wanted.items():
            have = stock_of(pid)
            if wanted_qty > have and setting("allow_negative_stock") != "1":
                name = q("SELECT name FROM products WHERE id = ?", (pid,), one=True)["name"]
                error = f"Not enough stock for {name}: you have {have:g}, invoice needs {wanted_qty:g}."
        redeem = int(fnum(request.form.get("points_redeem")))
        if redeem < 0 or (customer and redeem > customer["points"]):
            error = f"Customer has only {customer['points']} points."
        elif redeem and redeem < fnum(setting("min_redeem_points")):
            error = f"Points can be used from {setting('min_redeem_points')} points and up."
        if error:
            flash(error, "error")
            prefill = lines
        else:
            vat_rate = fnum(setting("vat_rate"))
            gross = sum(l["qty"] * l["price"] for l in lines)
            subtotal = sum(l["qty"] * l["price"] * (1 - l["disc"] / 100) for l in lines)
            line_discount = gross - subtotal
            discount = min(max(fnum(request.form.get("discount")), 0), subtotal)
            points_discount = min(redeem * fnum(setting("point_value")), subtotal - discount)
            taxable = subtotal - discount - points_discount
            vat = round(taxable * vat_rate / 100, 2)
            total = round(taxable + vat, 2)
            per = fnum(setting("points_per_amount"))
            earns = customer_id != 1 or setting("walkin_points") == "1"
            earned = int(math.floor(total / per)) if per > 0 and earns else 0
            d = request.form.get("date") or today()
            db = get_db()
            cost = 0
            cur = db.execute("""INSERT INTO sales(date, customer_id, salesman_id, preorder_id, subtotal, line_discount,
                                  discount, points_redeemed, points_discount, vat, total, points_earned, note)
                                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                             (d, customer_id, salesman_id, preorder["id"] if preorder else None,
                              round(subtotal, 2), round(line_discount, 2), round(discount, 2), redeem,
                              round(points_discount, 2), vat, total, earned, request.form.get("note", "")))
            sid = cur.lastrowid
            for l in lines:
                cp = q("SELECT buy_price FROM products WHERE id = ?", (l["product_id"],), one=True)["buy_price"]
                cost += cp * l["qty"]
                db.execute("""INSERT INTO sale_items(sale_id, product_id, qty, price, discount_pct, cost_price)
                              VALUES (?,?,?,?,?,?)""", (sid, l["product_id"], l["qty"], l["price"], l["disc"], cp))
                db.execute("INSERT INTO stock_moves(date, product_id, qty, kind, ref) VALUES (?,?,?,?,?)",
                           (d, l["product_id"], -l["qty"], "sale", f"INV-{sid}"))
            db.execute("UPDATE sales SET cost = ? WHERE id = ?", (round(cost, 2), sid))
            if redeem:
                db.execute("INSERT INTO points_log(date, customer_id, points, reason, sale_id) VALUES (?,?,?,?,?)",
                           (d, customer_id, -redeem, "Redeemed on invoice", sid))
            if earned:
                db.execute("INSERT INTO points_log(date, customer_id, points, reason, sale_id) VALUES (?,?,?,?,?)",
                           (d, customer_id, earned, "Earned on invoice", sid))
            db.execute("UPDATE customers SET points = points - ? + ? WHERE id = ?", (redeem, earned, customer_id))
            paid = min(max(fnum(request.form.get("paid")), 0), total)
            if paid > 0:
                db.execute("""INSERT INTO payments(date, kind, customer_id, amount, method, ref)
                              VALUES (?, 'customer_receipt', ?, ?, ?, ?)""",
                           (d, customer_id, paid, request.form.get("method", "cash"), f"INV-{sid}"))
            if preorder:
                db.execute("UPDATE preorders SET status = 'done' WHERE id = ?", (preorder["id"],))
            if request.form.get("deliver"):
                db.execute("INSERT INTO deliveries(sale_id, address, scheduled) VALUES (?,?,?)",
                           (sid, (customer["address"] if customer else "") or "", d))
            db.commit()
            flash(f"Invoice INV-{sid} saved.", "ok")
            return redirect(url_for("sale_view", sid=sid))

    return render_template("sale_form.html", customers=q("SELECT * FROM customers ORDER BY id = 1 DESC, name"),
                           salesmen=salesmen(), products=products_for_form(), preorder=preorder, prefill=prefill)


def sale_or_404(sid):
    s = q("""SELECT s.*, c.name AS customer, c.phone AS customer_phone, c.address AS customer_address,
                    c.vat_no AS customer_vat, e.name AS salesman
             FROM sales s JOIN customers c ON c.id = s.customer_id LEFT JOIN employees e ON e.id = s.salesman_id
             WHERE s.id = ?""", (sid,), one=True) or abort(404)
    if not can("all_sales", "deliveries") and s["salesman_id"] != current_user()["employee_id"]:
        abort(403)
    return s


@app.route("/sales/<int:sid>")
@need("sales", "all_sales", "deliveries")
def sale_view(sid):
    s = sale_or_404(sid)
    items = q("""SELECT i.*, p.name, p.unit FROM sale_items i JOIN products p ON p.id = i.product_id
                 WHERE i.sale_id = ?""", (sid,))
    paid = scalar("SELECT SUM(amount) FROM payments WHERE ref = ? AND kind = 'customer_receipt'", (f"INV-{sid}",))
    delivery = q("""SELECT d.*, e.name AS driver FROM deliveries d LEFT JOIN employees e ON e.id = d.driver_id
                    WHERE d.sale_id = ?""", (sid,), one=True)
    pays = q("SELECT * FROM payments WHERE ref = ? AND kind = 'customer_receipt' ORDER BY date, id", (f"INV-{sid}",))
    qr = zatca_qr(s) if setting("show_qr") == "1" else None
    return render_template("sale_view.html", s=s, items=items, paid=paid, delivery=delivery, pays=pays, qr=qr)


# ---------------------------------------------------------------- pre-orders

@app.route("/preorders")
@need("sales", "all_sales")
def preorders():
    status = request.args.get("status", "open")
    args = [status]
    own = ""
    if not can("all_sales"):
        own = " AND p.salesman_id = ?"
        args.append(current_user()["employee_id"] or -1)
    rows = q(f"""SELECT p.*, c.name AS customer, e.name AS salesman,
                   (SELECT SUM(qty*price) FROM preorder_items WHERE preorder_id = p.id) AS amount
                 FROM preorders p JOIN customers c ON c.id = p.customer_id
                 LEFT JOIN employees e ON e.id = p.salesman_id
                 WHERE p.status = ?{own} ORDER BY p.expected_date, p.id""", args)
    # What stock is needed to fill all open pre-orders.
    needed = q("""SELECT pr.id, pr.name, pr.unit, SUM(i.qty) AS needed,
                    (SELECT COALESCE(SUM(qty),0) FROM stock_moves WHERE product_id = pr.id) AS balance
                  FROM preorder_items i JOIN preorders p ON p.id = i.preorder_id
                  JOIN products pr ON pr.id = i.product_id
                  WHERE p.status = 'open' GROUP BY pr.id ORDER BY pr.name""")
    return render_template("preorders.html", rows=rows, status=status, needed=needed)


@app.route("/preorders/new", methods=["GET", "POST"])
@need("sales")
def preorder_new():
    if request.method == "POST":
        lines = read_lines()
        if not request.form.get("customer_id") or not lines:
            flash("Choose a customer and add at least one product.", "error")
        else:
            salesman_id = request.form.get("salesman_id") or None
            if not can("all_sales"):
                salesman_id = current_user()["employee_id"]
            d = request.form.get("date") or today()
            deposit = max(fnum(request.form.get("deposit")), 0)
            cid = int(request.form["customer_id"])
            db = get_db()
            cur = db.execute("""INSERT INTO preorders(date, customer_id, salesman_id, expected_date, deposit, note)
                                VALUES (?,?,?,?,?,?)""",
                             (d, cid, salesman_id, request.form.get("expected_date"), deposit, request.form.get("note", "")))
            pid = cur.lastrowid
            for l in lines:
                db.execute("INSERT INTO preorder_items(preorder_id, product_id, qty, price) VALUES (?,?,?,?)",
                           (pid, l["product_id"], l["qty"], l["price"]))
            if deposit > 0:
                db.execute("""INSERT INTO payments(date, kind, customer_id, amount, method, ref, note)
                              VALUES (?, 'customer_receipt', ?, ?, ?, ?, 'Pre-order deposit')""",
                           (d, cid, deposit, request.form.get("method", "cash"), f"PRE-{pid}"))
            db.commit()
            flash(f"Pre-order PRE-{pid} saved.", "ok")
            return redirect(url_for("preorders"))
    return render_template("preorder_form.html", customers=q("SELECT * FROM customers WHERE id != 1 ORDER BY name"),
                           salesmen=salesmen(), products=products_for_form())


@app.route("/preorders/<int:pid>")
@need("sales", "all_sales")
def preorder_view(pid):
    p = q("""SELECT p.*, c.name AS customer, c.phone, e.name AS salesman FROM preorders p
             JOIN customers c ON c.id = p.customer_id LEFT JOIN employees e ON e.id = p.salesman_id
             WHERE p.id = ?""", (pid,), one=True) or abort(404)
    if not can("all_sales") and p["salesman_id"] != current_user()["employee_id"]:
        abort(403)
    items = q("""SELECT i.*, pr.name, pr.unit,
                   (SELECT COALESCE(SUM(qty),0) FROM stock_moves WHERE product_id = pr.id) AS balance
                 FROM preorder_items i JOIN products pr ON pr.id = i.product_id WHERE i.preorder_id = ?""", (pid,))
    return render_template("preorder_view.html", p=p, items=items)


@app.route("/preorders/<int:pid>/cancel", methods=["POST"])
@need("sales")
def preorder_cancel(pid):
    p = q("SELECT * FROM preorders WHERE id = ?", (pid,), one=True) or abort(404)
    if not can("all_sales") and p["salesman_id"] != current_user()["employee_id"]:
        abort(403)
    db = get_db()
    db.execute("UPDATE preorders SET status = 'cancelled' WHERE id = ? AND status = 'open'", (pid,))
    db.commit()
    flash(f"Pre-order PRE-{pid} cancelled. If a deposit was paid, refund it from Accounts.", "ok")
    return redirect(url_for("preorders"))


# ---------------------------------------------------------------- deliveries

@app.route("/deliveries", methods=["GET", "POST"])
@need("deliveries", "sales")
def deliveries():
    if request.method == "POST":
        did = int(request.form["id"])
        status = request.form["status"]
        db = get_db()
        db.execute("""UPDATE deliveries SET driver_id = ?, status = ?, scheduled = ?, fee = ?, address = ?,
                        delivered_at = CASE WHEN ? = 'delivered' THEN COALESCE(delivered_at, ?) ELSE NULL END
                      WHERE id = ?""",
                   (request.form.get("driver_id") or None, status, request.form.get("scheduled"),
                    fnum(request.form.get("fee")), request.form.get("address", ""), status,
                    datetime.now().strftime("%Y-%m-%d %H:%M"), did))
        db.commit()
        flash("Delivery updated.", "ok")
        return redirect(url_for("deliveries", status=request.args.get("status", "active")))
    status = request.args.get("status", "active")
    where = "d.status IN ('pending','on_the_way')" if status == "active" else "d.status IN ('delivered','failed')"
    rows = q(f"""SELECT d.*, s.total, s.date AS sale_date, c.name AS customer, c.phone, e.name AS driver
                 FROM deliveries d JOIN sales s ON s.id = d.sale_id JOIN customers c ON c.id = s.customer_id
                 LEFT JOIN employees e ON e.id = d.driver_id WHERE {where} ORDER BY d.scheduled, d.id""")
    drivers = q("SELECT * FROM employees WHERE active = 1 ORDER BY job != 'driver', name")
    return render_template("deliveries.html", rows=rows, drivers=drivers, status=status)


@app.route("/sales/<int:sid>/deliver", methods=["POST"])
@need("deliveries", "sales")
def sale_deliver(sid):
    s = sale_or_404(sid)
    if not q("SELECT 1 FROM deliveries WHERE sale_id = ?", (sid,), one=True):
        db = get_db()
        db.execute("INSERT INTO deliveries(sale_id, address, scheduled) VALUES (?,?,?)",
                   (sid, s["customer_address"] or "", today()))
        db.commit()
        flash("Delivery created. Assign a driver below.", "ok")
    return redirect(url_for("deliveries"))


# ---------------------------------------------------------------- accounts

def customer_balances():
    return q("""SELECT c.id, c.name, c.phone,
                  COALESCE((SELECT SUM(total) FROM sales WHERE customer_id = c.id),0) AS billed,
                  COALESCE((SELECT SUM(amount) FROM payments WHERE customer_id = c.id AND kind='customer_receipt'),0) AS received,
                  COALESCE((SELECT SUM(total) FROM sales WHERE customer_id = c.id),0)
                  - COALESCE((SELECT SUM(amount) FROM payments WHERE customer_id = c.id AND kind='customer_receipt'),0) AS balance
                FROM customers c ORDER BY balance DESC""")


def vendor_balances():
    return q("""SELECT v.id, v.name, v.phone,
                  COALESCE((SELECT SUM(total) FROM purchases WHERE vendor_id = v.id),0) AS billed,
                  COALESCE((SELECT SUM(amount) FROM payments WHERE vendor_id = v.id AND kind='vendor_payment'),0) AS paid,
                  COALESCE((SELECT SUM(total) FROM purchases WHERE vendor_id = v.id),0)
                  - COALESCE((SELECT SUM(amount) FROM payments WHERE vendor_id = v.id AND kind='vendor_payment'),0) AS balance
                FROM vendors v ORDER BY balance DESC""")


PAYMENT_KINDS = {
    "customer_receipt": ("Money received from customer", 1),
    "other_income": ("Other income", 1),
    "vendor_payment": ("Payment to vendor", -1),
    "expense": ("Expense (rent, fuel, bills...)", -1),
    "salary": ("Salary paid", -1),
}


@app.route("/accounts", methods=["GET", "POST"])
@need("accounts")
def accounts():
    if request.method == "POST":
        kind = request.form["kind"]
        amount = fnum(request.form.get("amount"))
        if kind not in PAYMENT_KINDS or amount == 0:
            flash("Choose a type and enter an amount.", "error")
        else:
            db = get_db()
            db.execute("""INSERT INTO payments(date, kind, customer_id, vendor_id, employee_id, amount, method,
                            category, ref, note) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (request.form.get("date") or today(), kind,
                        request.form.get("customer_id") if kind == "customer_receipt" else None,
                        request.form.get("vendor_id") if kind == "vendor_payment" else None,
                        request.form.get("employee_id") if kind == "salary" else None,
                        amount, request.form.get("method", "cash"), request.form.get("category", ""),
                        request.form.get("ref", ""), request.form.get("note", "")))
            db.commit()
            flash("Entry saved.", "ok")
            return redirect(url_for("accounts"))
    d_from = request.args.get("from") or today()[:8] + "01"
    d_to = request.args.get("to") or today()
    rows = q("""SELECT p.*, c.name AS customer, v.name AS vendor, e.name AS employee FROM payments p
                LEFT JOIN customers c ON c.id = p.customer_id LEFT JOIN vendors v ON v.id = p.vendor_id
                LEFT JOIN employees e ON e.id = p.employee_id
                WHERE p.date BETWEEN ? AND ? ORDER BY p.date DESC, p.id DESC""", (d_from, d_to))
    money_in = sum(r["amount"] for r in rows if PAYMENT_KINDS[r["kind"]][1] > 0)
    money_out = sum(r["amount"] for r in rows if PAYMENT_KINDS[r["kind"]][1] < 0)
    by_method = {}
    for r in q("SELECT kind, method, amount FROM payments"):
        by_method[r["method"]] = by_method.get(r["method"], 0) + PAYMENT_KINDS[r["kind"]][1] * r["amount"]
    return render_template("accounts.html", rows=rows, kinds=PAYMENT_KINDS, money_in=money_in, money_out=money_out,
                           by_method=by_method, d_from=d_from, d_to=d_to,
                           customers=q("SELECT * FROM customers ORDER BY name"),
                           vendors=q("SELECT * FROM vendors ORDER BY name"),
                           employees=q("SELECT * FROM employees WHERE active = 1 ORDER BY name"),
                           cust_bal=[r for r in customer_balances() if abs(r["balance"]) > 0.005],
                           vend_bal=[r for r in vendor_balances() if abs(r["balance"]) > 0.005])


# ---------------------------------------------------------------- HR

@app.route("/hr/attendance", methods=["GET", "POST"])
@need("hr")
def attendance():
    d = request.values.get("date") or today()
    employees = q("SELECT * FROM employees WHERE active = 1 ORDER BY name")
    if request.method == "POST":
        db = get_db()
        for e in employees:
            st = request.form.get(f"st_{e['id']}")
            if st:
                db.execute("""INSERT INTO attendance(employee_id, date, status) VALUES (?,?,?)
                              ON CONFLICT(employee_id, date) DO UPDATE SET status = excluded.status""",
                           (e["id"], d, st))
        db.commit()
        flash(f"Attendance saved for {d}.", "ok")
        return redirect(url_for("attendance", date=d))
    marks = {r["employee_id"]: r["status"] for r in q("SELECT * FROM attendance WHERE date = ?", (d,))}
    month = d[:7]
    summary = q("""SELECT e.id, e.name, e.salary,
                     SUM(a.status = 'present') AS present, SUM(a.status = 'absent') AS absent,
                     SUM(a.status = 'leave') AS leave, SUM(a.status = 'half') AS half,
                     (SELECT COALESCE(SUM(amount),0) FROM payments WHERE kind='salary' AND employee_id = e.id
                        AND substr(date,1,7) = ?) AS salary_paid
                   FROM employees e LEFT JOIN attendance a ON a.employee_id = e.id AND substr(a.date,1,7) = ?
                   WHERE e.active = 1 GROUP BY e.id ORDER BY e.name""", (month, month))
    return render_template("attendance.html", employees=employees, marks=marks, d=d, summary=summary, month=month)


@app.route("/users")
@need("settings")
def users():
    rows = q("SELECT u.*, e.name AS employee FROM users u LEFT JOIN employees e ON e.id = u.employee_id ORDER BY u.username")
    return render_template("users.html", rows=rows, perms=dict(PERMS))


@app.route("/users/new", methods=["GET", "POST"])
@app.route("/users/<int:uid>", methods=["GET", "POST"])
@need("settings")
def user_form(uid=None):
    row = q("SELECT * FROM users WHERE id = ?", (uid,), one=True) if uid else None
    if uid and not row:
        abort(404)
    if request.method == "POST":
        f = request.form
        username = f.get("username", "").strip()
        role = f.get("role") if f.get("role") in ROLE_PRESETS else "salesman"
        perms = ",".join(p for p, _ in PERMS if f.get("perm_" + p))
        active = 1 if f.get("active") else 0
        password = f.get("password", "")
        error = None
        if not username:
            error = "Username is required."
        elif q("SELECT 1 FROM users WHERE username = ? AND id != ?", (username, uid or 0), one=True):
            error = "That username is already taken."
        elif not uid and len(password) < 4:
            error = "Give the new user a password of at least 4 characters."
        elif password and len(password) < 4:
            error = "Password must be at least 4 characters."
        elif uid == current_user()["id"] and (role != row["role"] or not active):
            error = "You can't change your own role or switch yourself off."
        elif row and row["role"] == "admin" and role != "admin" and \
                scalar("SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1") <= 1:
            error = "Keep at least one admin user."
        if error:
            flash(error, "error")
            return render_template("user_form.html", row=f, uid=uid, perms=PERMS, presets=ROLE_PRESETS,
                                   employees=q("SELECT * FROM employees ORDER BY name"), have=set(perms.split(",")))
        db = get_db()
        vals = (username, f.get("full_name", "").strip(), role, f.get("employee_id") or None, perms, active)
        if uid:
            db.execute("UPDATE users SET username=?, full_name=?, role=?, employee_id=?, perms=?, active=? WHERE id=?", vals + (uid,))
            if password:
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(password), uid))
        else:
            db.execute("INSERT INTO users(username, full_name, role, employee_id, perms, active, password_hash) VALUES (?,?,?,?,?,?,?)",
                       vals + (generate_password_hash(password),))
        db.commit()
        flash(f"User {username} saved.", "ok")
        return redirect(url_for("users"))
    have = set(((row["perms"] if row else None) or ",".join(ROLE_PRESETS["salesman"])).split(","))
    return render_template("user_form.html", row=row, uid=uid, perms=PERMS, presets=ROLE_PRESETS,
                           employees=q("SELECT * FROM employees ORDER BY name"), have=have)


@app.route("/users/<int:uid>/delete", methods=["POST"])
@need("settings")
def user_delete(uid):
    row = q("SELECT * FROM users WHERE id = ?", (uid,), one=True) or abort(404)
    if uid == current_user()["id"]:
        flash("You can't delete yourself.", "error")
    elif row["role"] == "admin" and scalar("SELECT COUNT(*) FROM users WHERE role = 'admin'") <= 1:
        flash("Keep at least one admin user.", "error")
    else:
        db = get_db()
        db.execute("DELETE FROM users WHERE id = ?", (uid,))
        db.commit()
        flash(f"User {row['username']} removed.", "ok")
    return redirect(url_for("users"))


@app.route("/hr/payroll", methods=["GET", "POST"])
@need("hr")
def payroll():
    month = request.values.get("month") or today()[:7]
    rows = []
    for e in q("SELECT * FROM employees WHERE active = 1 ORDER BY name"):
        absent = scalar("SELECT COUNT(*) FROM attendance WHERE employee_id = ? AND status = 'absent' AND substr(date,1,7) = ?", (e["id"], month))
        half = scalar("SELECT COUNT(*) FROM attendance WHERE employee_id = ? AND status = 'half' AND substr(date,1,7) = ?", (e["id"], month))
        net_sales = scalar("SELECT SUM(total - vat) FROM sales WHERE salesman_id = ? AND substr(date,1,7) = ?", (e["id"], month))
        commission = round(net_sales * (e["commission_pct"] or 0) / 100, 2)
        day_rate = (e["salary"] or 0) / 30
        deduction = round(day_rate * (absent + half * 0.5), 2)
        due = round((e["salary"] or 0) + commission - deduction, 2)
        paid = scalar("""SELECT SUM(amount) FROM payments WHERE kind = 'salary' AND employee_id = ?
                         AND (ref = ? OR (COALESCE(ref, '') NOT LIKE 'PAY-%' AND substr(date,1,7) = ?))""",
                      (e["id"], f"PAY-{month}", month))
        rows.append({"e": e, "absent": absent, "half": half, "net_sales": net_sales, "commission": commission,
                     "deduction": deduction, "due": due, "paid": paid})
    if request.method == "POST":
        if not can("accounts"):
            abort(403)
        eid = int(request.form["employee_id"])
        amount = fnum(request.form.get("amount"))
        if amount > 0:
            db = get_db()
            db.execute("""INSERT INTO payments(date, kind, employee_id, amount, method, ref, note)
                          VALUES (?, 'salary', ?, ?, ?, ?, ?)""",
                       (today(), eid, amount, request.form.get("method", "bank"), f"PAY-{month}", f"Salary {month}"))
            db.commit()
            flash("Salary payment saved in Accounts.", "ok")
        return redirect(url_for("payroll", month=month))
    return render_template("payroll.html", rows=rows, month=month)


@app.route("/points/adjust", methods=["POST"])
@need("customers")
def points_adjust():
    cid = int(request.form["customer_id"])
    pts = int(fnum(request.form.get("points")))
    c = q("SELECT * FROM customers WHERE id = ?", (cid,), one=True) or abort(404)
    if pts == 0:
        flash("Enter points to add (or a minus number to remove).", "error")
    elif c["points"] + pts < 0:
        flash(f"{c['name']} has only {c['points']} points.", "error")
    else:
        db = get_db()
        db.execute("INSERT INTO points_log(date, customer_id, points, reason) VALUES (?,?,?,?)",
                   (today(), cid, pts, request.form.get("reason") or "Manual adjustment"))
        db.execute("UPDATE customers SET points = points + ? WHERE id = ?", (pts, cid))
        db.commit()
        flash(f"Points updated for {c['name']}.", "ok")
    return redirect(url_for("report_points"))


@app.route("/sales/<int:sid>/pay", methods=["POST"])
@need("sales", "accounts")
def sale_pay(sid):
    s = sale_or_404(sid)
    paid = scalar("SELECT SUM(amount) FROM payments WHERE ref = ? AND kind = 'customer_receipt'", (f"INV-{sid}",))
    amount = min(fnum(request.form.get("amount")), round(s["total"] - paid, 2))
    if amount <= 0:
        flash("Nothing to collect on this invoice.", "error")
    else:
        db = get_db()
        db.execute("""INSERT INTO payments(date, kind, customer_id, amount, method, ref)
                      VALUES (?, 'customer_receipt', ?, ?, ?, ?)""",
                   (request.form.get("date") or today(), s["customer_id"], amount, request.form.get("method", "cash"), f"INV-{sid}"))
        db.commit()
        flash(f"Payment of {amount:,.2f} received.", "ok")
    return redirect(url_for("sale_view", sid=sid))


@app.route("/purchases/<int:pid>/pay", methods=["POST"])
@need("purchases", "accounts")
def purchase_pay(pid):
    p = q("SELECT * FROM purchases WHERE id = ?", (pid,), one=True) or abort(404)
    paid = scalar("SELECT SUM(amount) FROM payments WHERE ref = ? AND kind = 'vendor_payment'", (f"PUR-{pid}",))
    amount = min(fnum(request.form.get("amount")), round(p["total"] - paid, 2))
    if amount <= 0:
        flash("Nothing left to pay on this purchase.", "error")
    else:
        db = get_db()
        db.execute("""INSERT INTO payments(date, kind, vendor_id, amount, method, ref)
                      VALUES (?, 'vendor_payment', ?, ?, ?, ?)""",
                   (request.form.get("date") or today(), p["vendor_id"], amount, request.form.get("method", "cash"), f"PUR-{pid}"))
        db.commit()
        flash(f"Payment of {amount:,.2f} to vendor saved.", "ok")
    return redirect(url_for("purchase_view", pid=pid))


def csv_response(filename, header, rows):
    import csv
    import io
    buf = io.StringIO()
    buf.write("﻿")  # so Excel shows Arabic names correctly
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


def zatca_qr(s):
    """Saudi e-invoice (ZATCA phase 1) QR code as inline SVG, or None if qrcode is not installed."""
    try:
        import base64
        import io
        import qrcode
        import qrcode.image.svg
    except ImportError:
        return None
    def tlv(tag, value):
        b = str(value).encode("utf-8")
        return bytes([tag, len(b)]) + b
    stamp = s["date"] + "T12:00:00Z"
    data = (tlv(1, setting("company_name")) + tlv(2, setting("company_vat_no") or "-") + tlv(3, stamp) +
            tlv(4, f"{s['total']:.2f}") + tlv(5, f"{s['vat']:.2f}"))
    img = qrcode.make(base64.b64encode(data).decode(), image_factory=qrcode.image.svg.SvgPathImage, box_size=7, border=1)
    out = io.BytesIO()
    img.save(out)
    svg = out.getvalue().decode()
    return svg[svg.find("<svg"):]


# ---------------------------------------------------------------- reports

def date_range():
    return (request.args.get("from") or today()[:8] + "01", request.args.get("to") or today())


@app.route("/reports")
@need("reports", "finance_reports")
def reports():
    return render_template("reports.html")


@app.route("/reports/salesmen")
@need("reports", "finance_reports")
def report_salesmen():
    d_from, d_to = date_range()
    args = [d_from, d_to]
    own = ""
    if not can("all_sales"):
        own = " AND e.id = ?"
        args.append(current_user()["employee_id"] or -1)
    rows = q(f"""SELECT COALESCE(e.name, '(no salesman)') AS name, e.commission_pct,
                   COUNT(s.id) AS invoices, COUNT(DISTINCT s.customer_id) AS customers,
                   SUM(s.subtotal + s.line_discount) AS gross, SUM(s.line_discount + s.discount + s.points_discount) AS discounts,
                   SUM(s.total - s.vat) AS net, SUM(s.vat) AS vat, SUM(s.total) AS total,
                   SUM(s.total - s.vat - s.cost) AS profit
                 FROM sales s LEFT JOIN employees e ON e.id = s.salesman_id
                 WHERE s.date BETWEEN ? AND ?{own} GROUP BY s.salesman_id ORDER BY total DESC""", args)
    if request.args.get("csv"):
        return csv_response("salesmen.csv", ["Salesman", "Invoices", "Customers", "Gross", "Discounts", "Net", "VAT", "Total", "Commission"],
                            [[r["name"], r["invoices"], r["customers"], round(r["gross"] or 0, 2), round(r["discounts"] or 0, 2),
                              round(r["net"] or 0, 2), round(r["vat"] or 0, 2), round(r["total"] or 0, 2),
                              round((r["net"] or 0) * (r["commission_pct"] or 0) / 100, 2)] for r in rows])
    return render_template("report_salesmen.html", rows=rows, d_from=d_from, d_to=d_to)


@app.route("/reports/profit")
@need("finance_reports")
def report_profit():
    d_from, d_to = date_range()
    r = q("""SELECT COALESCE(SUM(total - vat),0) AS revenue, COALESCE(SUM(cost),0) AS cost,
                    COALESCE(SUM(vat),0) AS vat_out, COUNT(*) AS invoices,
                    COALESCE(SUM(line_discount + discount + points_discount),0) AS discounts
             FROM sales WHERE date BETWEEN ? AND ?""", (d_from, d_to), one=True)
    vat_in = scalar("SELECT SUM(vat) FROM purchases WHERE date BETWEEN ? AND ?", (d_from, d_to))
    purchases_total = scalar("SELECT SUM(total) FROM purchases WHERE date BETWEEN ? AND ?", (d_from, d_to))
    expenses = q("""SELECT COALESCE(NULLIF(category,''), 'Other') AS category, SUM(amount) AS amount FROM payments
                    WHERE kind = 'expense' AND date BETWEEN ? AND ? GROUP BY 1 ORDER BY 2 DESC""", (d_from, d_to))
    salaries = scalar("SELECT SUM(amount) FROM payments WHERE kind='salary' AND date BETWEEN ? AND ?", (d_from, d_to))
    other_income = scalar("SELECT SUM(amount) FROM payments WHERE kind='other_income' AND date BETWEEN ? AND ?", (d_from, d_to))
    total_exp = sum(e["amount"] for e in expenses) + salaries
    gross = r["revenue"] - r["cost"]
    net = gross + other_income - total_exp
    top = q("""SELECT p.name, SUM(i.qty) AS qty, SUM(i.qty * i.price * (1 - i.discount_pct/100)) AS amount,
                 SUM(i.qty * (i.price * (1 - i.discount_pct/100) - i.cost_price)) AS profit
               FROM sale_items i JOIN sales s ON s.id = i.sale_id JOIN products p ON p.id = i.product_id
               WHERE s.date BETWEEN ? AND ? GROUP BY p.id ORDER BY amount DESC LIMIT 15""", (d_from, d_to))
    return render_template("report_profit.html", r=r, vat_in=vat_in, purchases_total=purchases_total,
                           expenses=expenses, salaries=salaries, other_income=other_income, total_exp=total_exp,
                           gross=gross, net=net, top=top, d_from=d_from, d_to=d_to)


@app.route("/reports/points")
@need("reports", "customers")
def report_points():
    rows = q("SELECT * FROM customers WHERE id != 1 ORDER BY points DESC")
    log = q("""SELECT l.*, c.name FROM points_log l JOIN customers c ON c.id = l.customer_id
               ORDER BY l.id DESC LIMIT 100""")
    return render_template("report_points.html", rows=rows, log=log)


@app.route("/reports/discounts")
@need("finance_reports")
def report_discounts():
    d_from, d_to = date_range()
    rows = q("""SELECT s.*, c.name AS customer, e.name AS salesman FROM sales s
                JOIN customers c ON c.id = s.customer_id LEFT JOIN employees e ON e.id = s.salesman_id
                WHERE s.date BETWEEN ? AND ? AND (s.line_discount > 0 OR s.discount > 0 OR s.points_discount > 0)
                ORDER BY s.date DESC""", (d_from, d_to))
    return render_template("report_discounts.html", rows=rows, d_from=d_from, d_to=d_to)


@app.route("/customers/<int:cid>/statement")
@need("accounts")
def customer_statement(cid):
    c = q("SELECT * FROM customers WHERE id = ?", (cid,), one=True) or abort(404)
    entries = [{"date": s["date"], "ref": f"INV-{s['id']}", "desc": "Sale invoice", "debit": s["total"], "credit": 0}
               for s in q("SELECT * FROM sales WHERE customer_id = ?", (cid,))]
    entries += [{"date": p["date"], "ref": p["ref"] or "", "desc": "Payment received (" + p["method"] + ")",
                 "debit": 0, "credit": p["amount"]}
                for p in q("SELECT * FROM payments WHERE customer_id = ? AND kind='customer_receipt'", (cid,))]
    entries.sort(key=lambda e: (e["date"], e["credit"] > 0))
    bal = 0
    for e in entries:
        bal += e["debit"] - e["credit"]
        e["balance"] = bal
    return render_template("statement.html", party=c, entries=entries, kind="Customer")


@app.route("/vendors/<int:vid>/statement")
@need("accounts")
def vendor_statement(vid):
    v = q("SELECT * FROM vendors WHERE id = ?", (vid,), one=True) or abort(404)
    entries = [{"date": p["date"], "ref": f"PUR-{p['id']}", "desc": "Purchase " + (p["invoice_no"] or ""),
                "debit": p["total"], "credit": 0} for p in q("SELECT * FROM purchases WHERE vendor_id = ?", (vid,))]
    entries += [{"date": p["date"], "ref": p["ref"] or "", "desc": "Payment made (" + p["method"] + ")",
                 "debit": 0, "credit": p["amount"]}
                for p in q("SELECT * FROM payments WHERE vendor_id = ? AND kind='vendor_payment'", (vid,))]
    entries.sort(key=lambda e: (e["date"], e["credit"] > 0))
    bal = 0
    for e in entries:
        bal += e["debit"] - e["credit"]
        e["balance"] = bal
    return render_template("statement.html", party=v, entries=entries, kind="Vendor")


# ---------------------------------------------------------------- cancel mistakes

@app.route("/sales/<int:sid>/cancel", methods=["POST"])
@need("cancel")
def sale_cancel(sid):
    """Cancel a wrong invoice: stock goes back, points are reversed, its payments are removed."""
    s = q("SELECT * FROM sales WHERE id = ?", (sid,), one=True) or abort(404)
    db = get_db()
    for i in q("SELECT * FROM sale_items WHERE sale_id = ?", (sid,)):
        db.execute("INSERT INTO stock_moves(date, product_id, qty, kind, ref, note) VALUES (?,?,?,?,?,?)",
                   (today(), i["product_id"], i["qty"], "cancel_in", f"INV-{sid}", "Invoice cancelled"))
    db.execute("UPDATE customers SET points = points + ? - ? WHERE id = ?",
               (s["points_redeemed"], s["points_earned"], s["customer_id"]))
    db.execute("DELETE FROM points_log WHERE sale_id = ?", (sid,))
    db.execute("DELETE FROM payments WHERE ref = ? AND kind = 'customer_receipt'", (f"INV-{sid}",))
    db.execute("DELETE FROM deliveries WHERE sale_id = ?", (sid,))
    db.execute("DELETE FROM sale_items WHERE sale_id = ?", (sid,))
    if s["preorder_id"]:
        db.execute("UPDATE preorders SET status = 'open' WHERE id = ?", (s["preorder_id"],))
    db.execute("DELETE FROM sales WHERE id = ?", (sid,))
    db.commit()
    flash(f"Invoice INV-{sid} cancelled. Stock and points were put back.", "ok")
    return redirect(url_for("sales"))


@app.route("/purchases/<int:pid>/cancel", methods=["POST"])
@need("cancel")
def purchase_cancel(pid):
    q("SELECT 1 FROM purchases WHERE id = ?", (pid,), one=True) or abort(404)
    items = q("SELECT * FROM purchase_items WHERE purchase_id = ?", (pid,))
    for i in items:
        if stock_of(i["product_id"]) < i["qty"]:
            name = q("SELECT name FROM products WHERE id = ?", (i["product_id"],), one=True)["name"]
            flash(f"Can't cancel: some of the {name} from this purchase is already sold.", "error")
            return redirect(url_for("purchase_view", pid=pid))
    db = get_db()
    for i in items:
        db.execute("INSERT INTO stock_moves(date, product_id, qty, kind, ref, note) VALUES (?,?,?,?,?,?)",
                   (today(), i["product_id"], -i["qty"], "cancel_out", f"PUR-{pid}", "Purchase cancelled"))
    db.execute("DELETE FROM payments WHERE ref = ? AND kind = 'vendor_payment'", (f"PUR-{pid}",))
    db.execute("DELETE FROM purchase_items WHERE purchase_id = ?", (pid,))
    db.execute("DELETE FROM purchases WHERE id = ?", (pid,))
    db.commit()
    flash(f"Purchase PUR-{pid} cancelled and its stock removed.", "ok")
    return redirect(url_for("purchases"))


@app.route("/payments/<int:pid>/delete", methods=["POST"])
@need("cancel")
def payment_delete(pid):
    db = get_db()
    db.execute("DELETE FROM payments WHERE id = ?", (pid,))
    db.commit()
    flash("Entry deleted.", "ok")
    return redirect(request.referrer or url_for("accounts"))


@app.route("/sw.js")
def service_worker():
    # Tiny service worker so the browser offers "Install app" with our icon. It does not cache anything.
    js = "self.addEventListener('install',e=>self.skipWaiting());self.addEventListener('fetch',()=>{});"
    return Response(js, mimetype="application/javascript", headers={"Cache-Control": "no-cache"})


@app.route("/favicon.ico")
def favicon():
    return send_file(os.path.join(BASE_DIR, "static", "icons", "app.ico"), max_age=86400)


# ---------------------------------------------------------------- settings

@app.route("/settings", methods=["GET", "POST"])
@need("settings")
def settings_page():
    if request.method == "POST":
        db = get_db()
        for k in DEFAULT_SETTINGS:
            if k in ("allow_negative_stock", "walkin_points", "show_qr"):
                if request.form.get("_section") == "rules":
                    db.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                               (k, "1" if request.form.get(k) else "0"))
            elif k in request.form:
                db.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                           (k, request.form[k].strip()))
        f = request.files.get("logo")
        if f and f.filename:
            ext = f.filename.rsplit(".", 1)[-1].lower()
            if ext not in ("png", "jpg", "jpeg", "webp", "gif"):
                flash("Logo must be a PNG, JPG, WEBP or GIF image.", "error")
                return redirect(url_for("settings_page", tab=request.form.get("_section")))
            old = logo_path()
            if old:
                os.remove(old)
            f.save(os.path.join(DATA_DIR, "logo." + ext))
        if request.form.get("remove_logo") and logo_path():
            os.remove(logo_path())
        db.commit()
        flash("Settings saved.", "ok")
        return redirect(url_for("settings_page", tab=request.form.get("_section")))
    return render_template("settings.html", tab=request.args.get("tab") or "company",
                           counts={t: scalar(f"SELECT COUNT(*) FROM {t}") for t in ("products", "customers", "vendors", "sales", "purchases", "employees")})


@app.route("/settings/backup")
@need("settings")
def backup():
    import shutil
    import tempfile
    tmp = os.path.join(tempfile.mkdtemp(), "backup.db")
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(tmp)
    src.backup(dst)
    src.close()
    dst.close()
    name = f"vm-wholesale-backup-{datetime.now().strftime('%Y-%m-%d-%H%M')}.db"
    resp = send_file(tmp, as_attachment=True, download_name=name)
    resp.call_on_close(lambda: shutil.rmtree(os.path.dirname(tmp), ignore_errors=True))
    return resp


init_db()

if __name__ == "__main__":
    import threading
    import webbrowser
    port = int(os.environ.get("PORT", 5000))
    url = f"http://localhost:{port}"
    print("\n  ==============================================")
    print("   VM Wholesale is running.")
    print(f"   Open {url} in your browser.")
    print("   First login: admin / admin")
    print("   Keep this window open while you use the app.")
    print("  ==============================================\n")
    if not os.environ.get("VM_NO_BROWSER"):
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    host = os.environ.get("VM_HOST", "127.0.0.1")
    try:
        from waitress import serve  # sturdier server for everyday use
        serve(app, host=host, port=port, threads=8)
    except ImportError:
        app.run(host=host, port=port, debug=False)
