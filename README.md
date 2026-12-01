# VM Wholesale

A simple system to run a wholesale trading business: buying from vendors, stock in and out, selling,
discounts, loyalty points, pre-orders, delivery, accounts, staff and per-salesman reports.

It is a small website that runs on your own computer. You open it in your web browser.
All your data is kept in one file: `data/business.db`.

## Install it (Windows, recommended)

1. Install **Python 3** from https://www.python.org/downloads/ and tick **"Add python.exe to PATH"** on the first screen.
2. Download this project (green **Code** button, then **Download ZIP**) and unzip it.
3. Double-click **`install-windows.bat`**. It takes about a minute the first time.

After that:

- A **VM Wholesale** icon is on your Desktop and in the Start menu. Click it to open the app in its own window.
- It **starts by itself with Windows** in the background, so it is always ready. There is no black window to keep open.
- Your data is kept in `%LOCALAPPDATA%\VM Wholesale\data`, apart from the program.
  **To update**, download the new ZIP and run `install-windows.bat` again. Your data is not touched.
- To stop it: Start menu > VM Wholesale > **Stop VM Wholesale**. To remove it: `uninstall-windows.bat` (it asks before deleting data).
- In Edge or Chrome you can also use the **Install app** button in the address bar.

Log in with **admin / admin** the first time, then change the password (key icon at the top).

## Quick try without installing

Double-click `start-windows.bat` (Mac/Linux: `sh start-mac-linux.sh`). Keep the black window open while you use it.

## Use it on several computers or phones

- **Same shop/office Wi-Fi:** on the main computer, set `VM_HOST=0.0.0.0` before starting, then open
  `http://<main computer's IP>:5000` on the other devices. The main computer must stay on.
- **From anywhere (online):** the app can run on a small cloud server (for example PythonAnywhere or a
  small VPS, roughly 5 to 10 USD a month). Then everyone opens it with a web address, and nothing needs installing.

## First steps

1. **Company settings**: your company name (English and Arabic), VAT and CR numbers, address, logo,
   invoice footer, VAT %, loyalty point rules and stock rules.
2. **Products**: add what you sell, with buy price and sell price.
3. **Stock balance > Manual stock in / out**: enter the stock you already have (opening stock).
4. **Vendors**, **Customers**, **Employees**: add them.
5. **Users & permissions**: give each person their own login. Pick a role (manager, accountant, storekeeper,
   salesman, driver) and tick exactly what they may see and do. Link salesmen to their employee record.

## What each part does

| Part | What it does |
|---|---|
| **Purchases** | Record what you buy from a vendor. Stock goes **up** automatically. Record how much you paid now; the rest shows as owed to the vendor. |
| **Stock balance** | Every product with total in, total out and current balance. Click a product to see its full stock card. Red = out of stock, orange = low. |
| **Manual stock in / out** | Opening stock, damaged goods, samples, customer returns. |
| **New sale** | Make a tax invoice with your logo and the ZATCA QR code. Stock goes **down** automatically. You can't sell more than you have. Discount per line (%) and on the whole invoice (amount). Customer can use loyalty points. Leave "Paid now" empty for a credit sale and press **Receive payment** on the invoice when the customer pays. |
| **Loyalty points** | Customers earn points on each invoice and use them as money off a later invoice. Walk-in customers do not earn points. |
| **Pre-orders** | Take an order before you have the stock, with an optional deposit. The page shows what you need to buy to fill all open pre-orders. Press **Make invoice** when the goods arrive. |
| **Deliveries** | Orders to deliver: driver, date, address, fee and status (pending, on the way, delivered, failed). |
| **Accounts** | All money in and out: customer payments, vendor payments, expenses (rent, fuel...), salaries. Shows who owes you and who you owe, with a printable statement for each customer and vendor. |
| **Employees / Attendance** | Staff list with salary and commission %, and daily attendance with a monthly summary. |
| **Payroll** | Each month: salary + sales commission - absent days, with a Pay button that records it in Accounts. |
| **Company settings** | Company details and logo for invoices, tax, points and stock rules, and **Download backup**. |
| **Users & permissions** | Logins, roles, and 13 permission boxes per user. Switch a user off without deleting them. |
| **Reports** | Sales by salesman (with commission), profit and loss, VAT estimate, discounts given, loyalty points. |

**Made a mistake?** Open the invoice or purchase and press **Cancel**: stock, points and the payment are put back.
Wrong money entries can be deleted in **Accounts**.

**Salesman logins** can only make sales and pre-orders and see their own sales. **Admin** sees everything.

## Default rules (change them in Settings)

- Currency **SAR**, VAT **15%**. Prices you type are **before VAT**; VAT is added on the invoice.
- Points: **1 point for every 10 SAR** of invoice total; **1 point = 0.10 SAR** when used (100 points = 10 SAR).

## Excel

Sales invoices, stock balance and the salesman report have an **Export to Excel** button.

## Backup

**Company settings > Backup > Download backup** gives you a copy of everything. Keep it on a USB stick or Google Drive.
To restore, close the app, rename the backup to `business.db` and put it in the `data` folder.

## For developers

Python + Flask + SQLite, no other dependencies. `app.py` holds all routes, `schema.sql` the tables,
`templates/` the pages. Run the checks with `python tests/test_flow.py`.
