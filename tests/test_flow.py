"""End-to-end check of the main business flow. Run: python -m pytest tests  (or python tests/test_flow.py)"""
import os, re, sys, tempfile
os.environ["VM_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as vm  # noqa: E402


def login(c, u="admin", p="admin"):
    return c.post("/login", data={"username": u, "password": p}, follow_redirects=True)


def test_full_flow():
    c = vm.app.test_client()
    assert b"Dashboard" in login(c).data
    # master data
    c.post("/m/vendors/new", data={"name": "Al Noor Supplies"})
    c.post("/m/products/new", data={"name": "Rice 5kg", "sku": "R5", "unit": "bag", "buy_price": "20", "sell_price": "30", "reorder_level": "10"})
    c.post("/m/products/new", data={"name": "Oil 1L", "unit": "pcs", "buy_price": "8", "sell_price": "12"})
    c.post("/m/customers/new", data={"name": "Baqala One", "phone": "0500000000", "address": "Riyadh"})
    c.post("/m/employees/new", data={"name": "Ahmed", "job": "salesman", "salary": "3000", "commission_pct": "2", "active": "1"})
    c.post("/m/employees/new", data={"name": "Ravi", "job": "driver", "salary": "2500", "active": "1"})

    # purchase 100 rice + 50 oil, pay 1000 now
    r = c.post("/purchases/new", data={"vendor_id": "1", "product_id": ["1", "2"], "qty": ["100", "50"], "price": ["20", "8"],
                                       "discount": "0", "paid": "1000", "method": "bank", "update_cost": "1"}, follow_redirects=True)
    assert b"PUR-1" in r.data
    with vm.app.app_context():
        assert vm.stock_of(1) == 100 and vm.stock_of(2) == 50

    # cannot oversell
    r = c.post("/sales/new", data={"customer_id": "2", "product_id": ["1"], "qty": ["500"], "price": ["30"], "disc": ["0"]}, follow_redirects=True)
    assert b"Not enough stock" in r.data

    # sale: 10 rice @30 with 10% line disc = 270, + 5 oil @12 = 60 -> 330; invoice disc 30 -> 300; VAT 45 -> 345
    r = c.post("/sales/new", data={"customer_id": "2", "salesman_id": "1", "product_id": ["1", "2"], "qty": ["10", "5"],
                                   "price": ["30", "12"], "disc": ["10", "0"], "discount": "30", "points_redeem": "0",
                                   "paid": "200", "method": "cash", "deliver": "1"}, follow_redirects=True)
    assert b"INV-1" in r.data and b"345.00" in r.data
    with vm.app.app_context():
        s = vm.q("SELECT * FROM sales WHERE id=1", one=True)
        assert (s["subtotal"], s["vat"], s["total"], s["points_earned"], s["cost"]) == (330, 45, 345, 34, 240)
        assert vm.stock_of(1) == 90
        assert vm.q("SELECT points FROM customers WHERE id=2", one=True)["points"] == 34
        bal = {b["id"]: b["balance"] for b in vm.customer_balances()}
        assert bal[2] == 145
        vbal = {b["id"]: b["balance"] for b in vm.vendor_balances()}
        assert round(vbal[1], 2) == 1760

    # redeem 20 points (2 SAR) on next sale: 1 rice 30 - 2 = 28, VAT 4.2 -> 32.2
    r = c.post("/sales/new", data={"customer_id": "2", "product_id": ["1"], "qty": ["1"], "price": ["30"], "disc": ["0"],
                                   "points_redeem": "20"}, follow_redirects=True)
    with vm.app.app_context():
        s = vm.q("SELECT * FROM sales WHERE id=2", one=True)
        assert s["total"] == 32.2 and s["points_redeemed"] == 20
        assert vm.q("SELECT points FROM customers WHERE id=2", one=True)["points"] == 34 - 20 + 3

    # pre-order with deposit, then convert to invoice
    c.post("/preorders/new", data={"customer_id": "2", "salesman_id": "1", "product_id": ["2"], "qty": ["20"], "price": ["12"],
                                   "deposit": "50", "expected_date": "2030-01-01"})
    r = c.get("/sales/new?preorder_id=1")
    assert b"PRE-1" in r.data and b'"product_id": 2' in r.data
    c.post("/sales/new", data={"preorder_id": "1", "customer_id": "2", "salesman_id": "1", "product_id": ["2"], "qty": ["20"],
                               "price": ["12"], "disc": ["0"]})
    with vm.app.app_context():
        assert vm.q("SELECT status FROM preorders WHERE id=1", one=True)["status"] == "done"
        assert vm.stock_of(2) == 25

    # delivery
    r = c.get("/deliveries")
    assert b"INV-1" in r.data
    c.post("/deliveries", data={"id": "1", "driver_id": "2", "status": "delivered", "fee": "15", "address": "Riyadh", "scheduled": "2026-11-29"})
    with vm.app.app_context():
        assert vm.q("SELECT status FROM deliveries WHERE id=1", one=True)["status"] == "delivered"

    # accounts: expense + salary
    c.post("/accounts", data={"kind": "expense", "amount": "500", "category": "Rent", "method": "cash"})
    c.post("/accounts", data={"kind": "salary", "employee_id": "1", "amount": "3000", "method": "bank"})
    c.post("/hr/attendance", data={"date": vm.today(), "st_1": "present", "st_2": "absent"})

    # stock adjust out (damaged)
    c.post("/stock/adjust", data={"product_id": "1", "kind": "adjust_out", "qty": "2", "note": "damaged"})
    with vm.app.app_context():
        assert vm.stock_of(1) == 87

    # cancel a wrong invoice: stock, points and payment go back
    c.post("/sales/new", data={"customer_id": "2", "product_id": ["1"], "qty": ["4"], "price": ["30"], "disc": ["0"], "paid": "10"})
    with vm.app.app_context():
        sid = vm.scalar("SELECT MAX(id) FROM sales")
        pts_before = vm.q("SELECT points FROM customers WHERE id=2", one=True)["points"]
        earned = vm.q("SELECT points_earned FROM sales WHERE id=?", (sid,), one=True)["points_earned"]
    c.post(f"/sales/{sid}/cancel")
    with vm.app.app_context():
        assert vm.stock_of(1) == 87
        assert vm.q("SELECT points FROM customers WHERE id=2", one=True)["points"] == pts_before - earned
        assert vm.scalar("SELECT COUNT(*) FROM payments WHERE ref=?", (f"INV-{sid}",)) == 0
        assert vm.scalar("SELECT COUNT(*) FROM sales WHERE id=?", (sid,)) == 0

    # cancel purchase blocked when stock already sold
    r = c.post("/purchases/1/cancel", follow_redirects=True)
    assert b"Can" in r.data and b"already sold" in r.data

    # product with no unit gets "pcs"
    c.post("/m/products/new", data={"name": "Sugar"})
    with vm.app.app_context():
        assert vm.q("SELECT unit FROM products WHERE name='Sugar'", one=True)["unit"] == "pcs"

    # every page renders for admin
    for url in ["/", "/sales", "/sales/1", "/purchases", "/purchases/1", "/purchases/new", "/stock", "/stock/1", "/stock/adjust",
                "/preorders", "/preorders?status=done", "/preorders/1", "/preorders/new", "/deliveries?status=done",
                "/accounts", "/hr/attendance", "/hr/payroll", "/users", "/users/new", "/users/1", "/settings",
                "/settings?tab=invoice", "/settings?tab=rules", "/settings?tab=backup", "/sales?status=unpaid&salesman=1", "/reports", "/reports/salesmen", "/reports/profit",
                "/reports/points", "/reports/discounts", "/customers/2/statement", "/vendors/1/statement",
                "/m/products", "/m/vendors", "/m/customers", "/m/employees", "/m/products/1", "/m/employees/new", "/password"]:
        r = c.get(url)
        assert r.status_code == 200, (url, r.status_code)
    assert b"Ahmed" in c.get("/reports/salesmen").data

    # exports and backup
    assert c.get("/sales?csv=1").data.decode("utf-8-sig").startswith("Invoice,Date")
    assert b"Rice 5kg" in c.get("/stock?csv=1").data
    assert c.get("/reports/salesmen?csv=1").status_code == 200
    assert c.get("/settings/backup").data[:15] == b"SQLite format 3"

    # take the rest of a credit sale later; QR shown on invoice
    with vm.app.app_context():
        due = vm.q("SELECT total FROM sales WHERE id=1", one=True)["total"] - 200
    c.post("/sales/1/pay", data={"amount": "1000", "method": "bank"})
    with vm.app.app_context():
        assert round(vm.scalar("SELECT SUM(amount) FROM payments WHERE ref='INV-1'"), 2) == 345  # capped at the amount due
    assert b"<svg" in c.get("/sales/1").data
    c.post("/purchases/1/pay", data={"amount": "60", "method": "bank"})
    with vm.app.app_context():
        assert vm.scalar("SELECT SUM(amount) FROM payments WHERE ref='PUR-1'") == 1060

    # manual points
    c.post("/points/adjust", data={"customer_id": "2", "points": "5", "reason": "Bonus"})
    with vm.app.app_context():
        assert vm.q("SELECT reason FROM points_log ORDER BY id DESC LIMIT 1", one=True)["reason"] == "Bonus"

    # payroll: Ahmed had 1 present day; pay salary
    r = c.get("/hr/payroll")
    assert b"Ahmed" in r.data and b"Ravi" in r.data
    c.post("/hr/payroll", data={"month": vm.today()[:7], "employee_id": "2", "amount": "100", "method": "cash"})
    with vm.app.app_context():
        assert vm.scalar("SELECT COUNT(*) FROM payments WHERE ref = ?", ("PAY-" + vm.today()[:7],)) == 1

    # company settings
    c.post("/settings", data={"_section": "company", "company_name": "Vivek Trading", "company_vat_no": "300000000000003"})
    c.post("/settings", data={"_section": "rules", "currency": "SAR", "vat_rate": "15", "points_per_amount": "10",
                              "point_value": "0.1", "min_redeem_points": "50", "show_qr": "1"})
    assert b"Vivek Trading" in c.get("/sales/1").data
    r = c.post("/sales/new", data={"customer_id": "2", "product_id": ["1"], "qty": ["1"], "price": ["30"], "disc": ["0"],
                                   "points_redeem": "10"}, follow_redirects=True)
    assert b"from 50 points" in r.data

    # salesman login sees only own data and no admin pages
    r = c.post("/users/new", data={"username": "ahmed", "full_name": "Ahmed Ali", "password": "1234", "role": "salesman",
                                   "employee_id": "1", "active": "1", "perm_sales": "1", "perm_customers": "1", "perm_reports": "1"},
               follow_redirects=True)
    assert b"Ahmed Ali" in r.data
    s = vm.app.test_client()
    assert b"Dashboard" in login(s, "ahmed", "1234").data
    assert s.get("/accounts").status_code == 403
    assert s.get("/users").status_code == 403 and s.get("/settings").status_code == 403
    assert s.get("/hr/payroll").status_code == 403
    assert b"Purchases" not in s.get("/").data
    assert s.get("/purchases").status_code == 403
    assert s.get("/sales/2").status_code == 403   # sale 2 had no salesman
    assert s.get("/sales/1").status_code == 200
    r = s.post("/sales/new", data={"customer_id": "1", "salesman_id": "", "product_id": ["2"], "qty": ["1"], "price": ["12"], "disc": ["0"]}, follow_redirects=True)
    with vm.app.app_context():
        assert vm.q("SELECT salesman_id FROM sales ORDER BY id DESC LIMIT 1", one=True)["salesman_id"] == 1

    # switched-off user can't log in; give Ahmed accounts access instead
    c.post("/users/2", data={"username": "ahmed", "role": "salesman", "employee_id": "1", "perm_sales": "1"})
    assert b"switched off" in login(vm.app.test_client(), "ahmed", "1234").data
    c.post("/users/2", data={"username": "ahmed", "role": "salesman", "employee_id": "1", "active": "1",
                             "perm_sales": "1", "perm_accounts": "1"})
    s2 = vm.app.test_client(); login(s2, "ahmed", "1234")
    assert s2.get("/accounts").status_code == 200

    # an admin can't lock themselves out
    r = c.post("/users/1", data={"username": "admin", "role": "salesman", "active": "1"}, follow_redirects=True)
    assert b"own role" in r.data


if __name__ == "__main__":
    test_full_flow()
    print("All checks passed.")
