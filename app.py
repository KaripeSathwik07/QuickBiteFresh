from flask import Flask, jsonify, render_template, request, redirect, url_for, session, abort, flash
import re
import uuid
import sqlite3
from contextlib import closing, contextmanager
import os
import secrets
import hmac
import hashlib
import json
from razorpay_gateway import RazorpayGateway, GatewayError, signature_matches
from pathlib import Path
from datetime import datetime, timedelta, timezone
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["DATABASE"] = str(Path(app.instance_path) / "quickbite.sqlite3")
app.config["SECRET_KEY"] = os.environ.get("QUICKBITE_SECRET_KEY") or secrets.token_hex(32)
app.config["ADMIN_PASSWORD"] = os.environ.get("QUICKBITE_ADMIN_PASSWORD", "")
app.config["RAZORPAY_KEY_ID"] = os.environ.get("RAZORPAY_KEY_ID", "")
app.config["RAZORPAY_KEY_SECRET"] = os.environ.get("RAZORPAY_KEY_SECRET", "")
app.config["RAZORPAY_WEBHOOK_SECRET"] = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("QUICKBITE_HTTPS", "") == "1"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
STATUSES = ("Pending", "Preparing", "Out for delivery", "Delivered", "Cancelled")

# The server owns menu prices so a checkout cannot change them.
RESTAURANTS = {
    "Spice Kitchen": {
        "cuisine": "Indian • Biryani",
        "rating": "⭐ 4.5 | 30 min",
        "menu": [
            {"name": "Chicken Biryani", "description": "Hyderabadi special biryani", "price": 220},
            {"name": "Paneer Biryani", "description": "Aromatic paneer biryani", "price": 180},
            {"name": "Veg Fried Rice", "description": "Fresh vegetable fried rice", "price": 150},
        ],
    },
    "Pizza Corner": {
        "cuisine": "Italian • Pizza",
        "rating": "⭐ 4.6 | 25 min",
        "menu": [
            {"name": "Margherita Pizza", "description": "Classic cheese pizza", "price": 199},
            {"name": "Farmhouse Pizza", "description": "Fresh vegetable toppings", "price": 299},
            {"name": "Garlic Bread", "description": "Crispy garlic bread", "price": 129},
        ],
    },
    "Burger House": {
        "cuisine": "Fast Food • Burgers",
        "rating": "⭐ 4.3 | 20 min",
        "menu": [
            {"name": "Classic Burger", "description": "Fresh and crispy burger", "price": 149},
            {"name": "Cheese Burger", "description": "Burger with extra cheese", "price": 179},
            {"name": "French Fries", "description": "Golden crispy fries", "price": 99},
        ],
    },
}
DISCOVERY_CARDS = [
    {"name": "Spice Kitchen", "image": "biryani.jpg", "category": "Indian", "cuisine": "Indian · Biryani", "rating": "4.5", "time": "30 min"},
    {"name": "Pizza Corner", "image": "pizza.jpg", "category": "Pizza", "cuisine": "Italian · Pizza", "rating": "4.6", "time": "25 min"},
    {"name": "Burger House", "image": "burger.jpg", "category": "Burgers", "cuisine": "Fast Food · Burgers", "rating": "4.3", "time": "20 min"},
]
OFFERS = {
    "SAVE10": {"label": "10% off, up to ₹100", "minimum": 299},
    "FLAT50": {"label": "₹50 off", "minimum": 499},
}
VEGETARIAN_ITEMS = {"Paneer Biryani", "Veg Fried Rice", "Margherita Pizza",
                    "Farmhouse Pizza", "Garlic Bread", "French Fries"}
DELIVERY_FEE = 40
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
MIN_SCHEDULE_LEAD = timedelta(hours=1)
MAX_SCHEDULE_AHEAD = timedelta(days=7)


@app.template_filter("delivery_time")
def delivery_time(value):
    if not value:
        return "As soon as possible"
    return datetime.fromisoformat(value).astimezone(INDIA_TIME).strftime("%d %b %Y, %I:%M %p IST")


def validate_scheduled_time(value, now=None):
    if value is None or value == "":
        return ""
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Choose a valid delivery time.")
    try:
        selected = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("Choose a valid delivery time.") from None
    if selected.tzinfo is None:
        raise ValueError("Choose a valid delivery time.")
    try:
        local = selected.astimezone(INDIA_TIME)
        utc = selected.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        raise ValueError("Choose a valid delivery time.") from None
    now = now or datetime.now(timezone.utc)
    if (local.minute not in (0, 30) or local.second or local.microsecond
            or selected < now + MIN_SCHEDULE_LEAD or selected > now + MAX_SCHEDULE_AHEAD):
        raise ValueError("That delivery time is no longer available. Choose another time.")
    return utc.isoformat(timespec="minutes")


def available_delivery_slots(now=None):
    now = now or datetime.now(timezone.utc)
    # Leave a short buffer so the first slot stays valid while checkout is open.
    earliest = (now + MIN_SCHEDULE_LEAD + timedelta(minutes=15)).astimezone(INDIA_TIME)
    slot = earliest.replace(minute=(earliest.minute // 30) * 30, second=0, microsecond=0)
    if slot < earliest:
        slot += timedelta(minutes=30)
    latest = now + MAX_SCHEDULE_AHEAD
    slots = []
    while slot <= latest:
        slots.append({
            "value": slot.astimezone(timezone.utc).isoformat(timespec="minutes"),
            "day": slot.strftime("%a, %d %b"),
            "label": slot.strftime("%I:%M %p"),
        })
        slot += timedelta(minutes=30)
    return slots
PRICES = {item["name"]: item["price"] for restaurant in RESTAURANTS.values()
          for item in restaurant["menu"]}


@contextmanager
def database_connection():
    """Open the database and upgrade older databases without losing orders."""
    database = Path(app.config["DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(database)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                address TEXT NOT NULL,
                subtotal INTEGER NOT NULL,
                delivery_fee INTEGER NOT NULL,
                total INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                status TEXT NOT NULL DEFAULT 'Pending',
                customer_id INTEGER REFERENCES customers(id)
            );
            CREATE TABLE IF NOT EXISTS menu_prices (
                name TEXT PRIMARY KEY,
                price INTEGER NOT NULL CHECK (price BETWEEN 1 AND 100000)
            );
            CREATE TABLE IF NOT EXISTS menu_availability (
                name TEXT PRIMARY KEY,
                available INTEGER NOT NULL CHECK (available IN (0, 1))
            );
            CREATE TABLE IF NOT EXISTS partner_applications (
                id INTEGER PRIMARY KEY,
                customer_id INTEGER NOT NULL REFERENCES customers(id),
                name TEXT NOT NULL,
                cuisine TEXT NOT NULL,
                address TEXT NOT NULL,
                menu_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS partner_restaurants (
                id INTEGER PRIMARY KEY,
                application_id INTEGER NOT NULL UNIQUE REFERENCES partner_applications(id),
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                cuisine TEXT NOT NULL,
                address TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS partner_items (
                name TEXT PRIMARY KEY COLLATE NOCASE,
                restaurant_id INTEGER NOT NULL REFERENCES partner_restaurants(id),
                description TEXT NOT NULL,
                price INTEGER NOT NULL CHECK (price BETWEEN 1 AND 100000),
                vegetarian INTEGER NOT NULL CHECK (vegetarian IN (0, 1))
            );
            CREATE TABLE IF NOT EXISTS courier_shares (
                order_id TEXT PRIMARY KEY REFERENCES orders(order_id),
                token_hash TEXT NOT NULL UNIQUE,
                expires_at TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                accuracy REAL,
                updated_at TEXT
            );
            CREATE TABLE IF NOT EXISTS delivery_addresses (
                id INTEGER PRIMARY KEY,
                customer_id INTEGER NOT NULL REFERENCES customers(id),
                label TEXT NOT NULL,
                address TEXT NOT NULL,
                UNIQUE (customer_id, address)
            );
            CREATE TABLE IF NOT EXISTS saved_restaurants (
                customer_id INTEGER NOT NULL REFERENCES customers(id),
                restaurant TEXT NOT NULL,
                PRIMARY KEY (customer_id, restaurant)
            );
            CREATE TABLE IF NOT EXISTS order_reviews (
                order_id TEXT PRIMARY KEY REFERENCES orders(order_id),
                rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
                comment TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY,
                order_id TEXT NOT NULL REFERENCES orders(order_id),
                name TEXT NOT NULL,
                price INTEGER NOT NULL,
                quantity INTEGER NOT NULL
            );
        """)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(orders)")}
            if "status" not in columns:
                connection.execute("ALTER TABLE orders ADD COLUMN status TEXT NOT NULL DEFAULT 'Pending'")
            if "customer_id" not in columns:
                connection.execute("ALTER TABLE orders ADD COLUMN customer_id INTEGER REFERENCES customers(id)")
            for column, definition in (
                ("discount", "INTEGER NOT NULL DEFAULT 0"),
                ("coupon", "TEXT NOT NULL DEFAULT ''"),
                ("delivery_instructions", "TEXT NOT NULL DEFAULT ''"),
                ("scheduled_for", "TEXT NOT NULL DEFAULT ''"),
                ("payment_method", "TEXT NOT NULL DEFAULT 'cash'"),
                ("payment_status", "TEXT NOT NULL DEFAULT 'unpaid'"),
                ("gateway_order_id", "TEXT NOT NULL DEFAULT ''"),
                ("payment_id", "TEXT NOT NULL DEFAULT ''"),
            ):
                if column not in columns:
                    connection.execute(f"ALTER TABLE orders ADD COLUMN {column} {definition}")
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS orders_gateway_id ON orders(gateway_order_id) WHERE gateway_order_id != ''")
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS orders_payment_id ON orders(payment_id) WHERE payment_id != ''")
            customer_columns = {row["name"] for row in connection.execute("PRAGMA table_info(customers)")}
            if "phone" not in customer_columns:
                connection.execute("ALTER TABLE customers ADD COLUMN phone TEXT NOT NULL DEFAULT ''")
            if "address" not in customer_columns:
                connection.execute("ALTER TABLE customers ADD COLUMN address TEXT NOT NULL DEFAULT ''")
            yield connection


class PriceChanged(Exception):
    pass


def restaurant_catalog(connection):
    catalog = {name: {**details, "menu": list(details["menu"])} for name, details in RESTAURANTS.items()}
    for row in connection.execute("SELECT * FROM partner_restaurants ORDER BY id"):
        catalog[row["name"]] = {"cuisine": row["cuisine"], "rating": "New | 30 min", "menu": [
            {"name": item["name"], "description": item["description"], "price": item["price"]}
            for item in connection.execute("SELECT * FROM partner_items WHERE restaurant_id = ? ORDER BY name", (row["id"],))
        ]}
    return catalog


def discovery_cards(connection):
    cards = list(DISCOVERY_CARDS)
    cards.extend({"name": row["name"], "image": "partner.svg", "category": row["cuisine"],
                  "cuisine": row["cuisine"], "rating": "0", "time": "30 min"}
                 for row in connection.execute("SELECT name, cuisine FROM partner_restaurants ORDER BY id"))
    return cards


def known_prices():
    with database_connection() as connection:
        return current_prices(connection)


def current_prices(connection):
    prices = PRICES.copy()
    prices.update({row["name"]: row["price"] for row in connection.execute("SELECT name, price FROM partner_items")})
    for row in connection.execute("SELECT name, price FROM menu_prices"):
        if row["name"] in prices:
            prices[row["name"]] = row["price"]
    return prices


def menu_with_prices(prices, unavailable, catalog=None, partner_vegetarian=None):
    catalog = catalog or RESTAURANTS
    vegetarian = VEGETARIAN_ITEMS | (partner_vegetarian or set())
    return {name: {**restaurant, "menu": [
        {**item, "price": prices[item["name"]], "available": item["name"] not in unavailable,
         "vegetarian": item["name"] in vegetarian}
        for item in restaurant["menu"]
    ]} for name, restaurant in catalog.items()}


class ItemUnavailable(Exception):
    pass


def unavailable_items(connection):
    return {row["name"] for row in connection.execute(
        "SELECT name FROM menu_availability WHERE available = 0"
    )}


def calculate_discount(code, subtotal):
    if not code:
        return 0
    if code not in OFFERS:
        raise ValueError("That offer code is not valid.")
    if subtotal < OFFERS[code]["minimum"]:
        raise ValueError(f"Add items worth at least ₹{OFFERS[code]['minimum']} to use {code}.")
    return min(subtotal // 10, 100) if code == "SAVE10" else 50


def save_order(order, expected_subtotal=None):
    """Save the order and its item prices together in one transaction."""
    with database_connection() as connection:
        unavailable = unavailable_items(connection)
        if any(item["name"] in unavailable for item in order["items"]):
            raise ItemUnavailable()
        prices = current_prices(connection)
        for item in order["items"]:
            item["price"] = prices[item["name"]]
        order["subtotal"] = sum(item["price"] * item["quantity"] for item in order["items"])
        order["discount"] = calculate_discount(order.get("coupon", ""), order["subtotal"])
        order["total"] = order["subtotal"] + order["delivery_fee"] - order["discount"]
        if expected_subtotal is not None and expected_subtotal != order["subtotal"]:
            raise PriceChanged()
        connection.execute(
            """INSERT INTO orders
               (order_id, customer_name, phone, address, subtotal, delivery_fee, total, customer_id,
                discount, coupon, delivery_instructions, scheduled_for, payment_method)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (order["order_id"], order["name"], order["phone"], order["address"],
             order["subtotal"], order["delivery_fee"], order["total"], session.get("customer_id"),
             order["discount"], order.get("coupon", ""), order.get("delivery_instructions", ""),
             order.get("scheduled_for", ""), order.get("payment_method", "cash")),
        )
        connection.executemany(
            """INSERT INTO order_items (order_id, name, price, quantity)
               VALUES (?, ?, ?, ?)""",
            [(order["order_id"], item["name"], item["price"], item["quantity"])
             for item in order["items"]],
        )


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def check_csrf():
    expected = session.get("csrf_token", "")
    supplied = request.form.get("csrf_token", "") or request.headers.get("X-CSRF-Token", "")
    if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
        abort(400, "Your form expired. Reload the page and try again.")


def require_admin():
    if not app.config["ADMIN_PASSWORD"]:
        abort(503, "Admin login is not configured. Set QUICKBITE_ADMIN_PASSWORD before starting Flask.")
    if not session.get("admin"):
        return redirect(url_for("admin_login"))
    return None


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if not app.config["ADMIN_PASSWORD"]:
        abort(503, "Admin login is not configured. Set QUICKBITE_ADMIN_PASSWORD before starting Flask.")
    if request.method == "POST":
        check_csrf()
        password = request.form.get("password", "")
        if hmac.compare_digest(password.encode(), app.config["ADMIN_PASSWORD"].encode()):
            customer_id = session.get("customer_id")
            session.clear()
            if customer_id:
                session["customer_id"] = customer_id
            session["admin"] = True
            csrf_token()
            return redirect(url_for("admin_orders"))
        flash("Incorrect password. Please try again.")
    elif session.get("admin"):
        return redirect(url_for("admin_orders"))
    return render_template("admin_login.html", csrf_token=csrf_token())


@app.get("/admin")
def admin_orders():
    access = require_admin()
    if access is not None:
        return access
    query = request.args.get("q", "").strip()[:100]
    status = request.args.get("status", "")
    if status and status not in STATUSES:
        abort(400, "Invalid status filter.")
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        abort(400, "Invalid page.")
    if page < 1:
        abort(400, "Invalid page.")
    conditions = []
    parameters = []
    if query:
        matches = ["instr(lower(order_id), lower(?)) > 0", "instr(lower(customer_name), lower(?)) > 0",
                   "instr(phone, ?) > 0"]
        parameters.extend([query, query, query])
        if re.fullmatch(r"[+0-9 ()-]+", query):
            digits = re.sub(r"[^0-9]", "", query)
            if digits:
                matches.append("instr(replace(replace(replace(replace(replace(phone, ' ', ''), '+', ''), '-', ''), '(', ''), ')', ''), ?) > 0")
                parameters.append(digits)
        conditions.append("(" + " OR ".join(matches) + ")")
    if status:
        conditions.append("status = ?")
        parameters.append(status)
    where = " AND ".join(conditions) if conditions else "1 = 1"
    per_page = 20
    with database_connection() as connection:
        total = connection.execute(f"SELECT COUNT(*) FROM orders WHERE {where}", parameters).fetchone()[0]
        pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, pages)
        orders = [dict(row) for row in connection.execute(
            f"""SELECT * FROM orders WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?""",
            [*parameters, per_page, (page - 1) * per_page],
        )]
        by_id = {order["order_id"]: order for order in orders}
        for order in orders:
            order["review"] = None
            order["items"] = []
        if by_id:
            placeholders = ",".join("?" for _ in by_id)
            for row in connection.execute(f"SELECT * FROM order_reviews WHERE order_id IN ({placeholders})", tuple(by_id)):
                by_id[row["order_id"]]["review"] = dict(row)
            for item in connection.execute(
                f"SELECT * FROM order_items WHERE order_id IN ({placeholders}) ORDER BY id", tuple(by_id)
            ):
                by_id[item["order_id"]]["items"].append(dict(item))
    return render_template("admin_orders.html", orders=orders, statuses=STATUSES, csrf_token=csrf_token(),
                           query=query, selected_status=status, page=page, pages=pages, total=total)


@app.get("/admin/sales")
def admin_sales():
    access = require_admin()
    if access is not None:
        return access
    period = request.args.get("period", "7")
    if period not in ("7", "30", "90", "all"):
        abort(400, "Invalid report period.")
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    start = today - timedelta(days=int(period) - 1) if period != "all" else None
    # SQLite timestamps are stored in UTC. Report days follow India Standard Time.
    condition = "1 = 1"
    parameters = ()
    if start:
        condition = "date(o.created_at, '+330 minutes') BETWEEN ? AND ?"
        parameters = (start.isoformat(), today.isoformat())
    with database_connection() as connection:
        counts = {row["status"]: row["count"] for row in connection.execute(
            f"SELECT o.status, COUNT(*) AS count FROM orders o WHERE {condition} GROUP BY o.status",
            parameters,
        )}
        daily = [dict(row) for row in connection.execute(
            f"""SELECT date(o.created_at, '+330 minutes') AS day, COUNT(*) AS count,
                       SUM(o.total) AS value
                FROM orders o WHERE {condition} AND o.status = 'Delivered'
                GROUP BY day ORDER BY day DESC""", parameters,
        )]
        dishes = [dict(row) for row in connection.execute(
            f"""SELECT i.name, SUM(i.quantity) AS quantity, SUM(i.price * i.quantity) AS value
                FROM order_items i JOIN orders o ON o.order_id = i.order_id
                WHERE {condition} AND o.status = 'Delivered'
                GROUP BY i.name ORDER BY quantity DESC, value DESC, i.name LIMIT 10""", parameters,
        )]
    return render_template("admin_sales.html", period=period, start=start, today=today,
                           counts=counts, statuses=STATUSES, daily=daily, dishes=dishes,
                           delivered_count=counts.get("Delivered", 0),
                           order_count=sum(counts.values()),
                           delivered_value=sum(day["value"] for day in daily))


@app.route("/admin/menu", methods=["GET", "POST"])
def admin_menu():
    access = require_admin()
    if access is not None:
        return access
    if request.method == "POST":
        check_csrf()
        name = request.form.get("name", "")
        available = request.form.get("available", "")
        if name not in known_prices() or available not in ("0", "1"):
            abort(400, "Invalid menu item or availability.")
        with database_connection() as connection:
            connection.execute(
                """INSERT INTO menu_availability (name, available) VALUES (?, ?)
                   ON CONFLICT(name) DO UPDATE SET available = excluded.available""",
                (name, int(available)),
            )
        flash("Menu availability updated.")
        return redirect(url_for("admin_menu"))
    with database_connection() as connection:
        unavailable = unavailable_items(connection)
        prices = current_prices(connection)
        catalog = restaurant_catalog(connection)
        veg = {row[0] for row in connection.execute("SELECT name FROM partner_items WHERE vegetarian = 1")}
    return render_template("admin_menu.html", restaurants=menu_with_prices(prices, unavailable, catalog, veg),
                           unavailable=unavailable, csrf_token=csrf_token())


@app.post("/admin/menu/price")
def admin_price():
    access = require_admin()
    if access is not None:
        return access
    check_csrf()
    name = request.form.get("name", "")
    action = request.form.get("action", "save")
    if name not in known_prices() or action not in ("save", "reset"):
        abort(400, "Invalid menu item.")
    price = request.form.get("price", "")
    if action == "save" and (not re.fullmatch(r"[0-9]{1,6}", price) or not 1 <= int(price) <= 100000):
        abort(400, "Enter a whole rupee amount between 1 and 100000.")
    with database_connection() as connection:
        if action == "reset":
            connection.execute("DELETE FROM menu_prices WHERE name = ?", (name,))
        else:
            connection.execute(
                """INSERT INTO menu_prices (name, price) VALUES (?, ?)
                   ON CONFLICT(name) DO UPDATE SET price = excluded.price""", (name, int(price))
            )
    flash("Menu price updated.")
    return redirect(url_for("admin_menu"))


@app.post("/admin/orders/<order_id>/status")
def update_status(order_id):
    access = require_admin()
    if access is not None:
        return access
    check_csrf()
    status = request.form.get("status", "")
    if status not in STATUSES:
        abort(400, "Invalid order status.")
    with database_connection() as connection:
        order = connection.execute("SELECT payment_method, payment_status FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if not order:
            abort(404, "Order not found.")
        if order["payment_method"] == "online" and order["payment_status"] != "paid" and status != "Cancelled":
            abort(409, "Online payment has not been confirmed.")
        if order["payment_method"] == "online" and order["payment_status"] == "paid" and status == "Cancelled":
            abort(409, "Arrange a refund before cancelling a paid order.")
        result = connection.execute("UPDATE orders SET status = ? WHERE order_id = ?", (status, order_id))
        if status in ("Delivered", "Cancelled"):
            connection.execute("DELETE FROM courier_shares WHERE order_id = ?", (order_id,))
        if result.rowcount == 0:
            abort(404, "Order not found.")
    flash("Order status updated.")
    filter_status = request.form.get("filter_status", "")
    if filter_status not in STATUSES:
        filter_status = ""
    page = request.form.get("page", "1")
    if not page.isdigit() or len(page) > 8 or int(page) < 1:
        page = "1"
    return redirect(url_for("admin_orders", q=request.form.get("q", "")[:100], status=filter_status, page=page))


@app.post("/admin/logout")
def admin_logout():
    access = require_admin()
    if access is not None:
        return access
    check_csrf()
    session.pop("admin", None)
    session.pop("csrf_token", None)
    return redirect(url_for("admin_login"))


@app.after_request
def protect_admin_responses(response):
    if request.path.startswith(("/admin", "/my-orders", "/saved-restaurants", "/delivery-addresses", "/partners", "/courier")) or (request.path == "/" and session.get("customer_id")) or request.path.startswith("/track-order") or request.path in ("/track-order", "/sign-in", "/register", "/my-orders", "/sign-out", "/profile"):
        response.headers["Cache-Control"] = "no-store"
    return response


def current_customer():
    customer_id = session.get("customer_id")
    if not customer_id:
        return None
    with database_connection() as connection:
        customer = connection.execute("SELECT id, name, email, phone, address FROM customers WHERE id = ?", (customer_id,)).fetchone()
    return dict(customer) if customer else None


def sign_in_customer(customer_id):
    admin = session.get("admin")
    session.clear()
    if admin:
        session["admin"] = True
    session["customer_id"] = customer_id
    csrf_token()


@app.route("/register", methods=["GET", "POST"])
def customer_register():
    if session.get("customer_id"):
        return redirect(url_for("customer_orders"))
    error = None
    name = email = ""
    if request.method == "POST":
        check_csrf()
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not 1 <= len(name) <= 100:
            error = "Enter your name (up to 100 characters)."
        elif len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            error = "Enter a valid email address."
        elif not 12 <= len(password) <= 128:
            error = "Use a password between 12 and 128 characters."
        else:
            password_hash = generate_password_hash(password)
            try:
                with database_connection() as connection:
                    cursor = connection.execute(
                        "INSERT INTO customers (name, email, password_hash) VALUES (?, ?, ?)",
                        (name, email, password_hash),
                    )
                    customer_id = cursor.lastrowid
            except sqlite3.IntegrityError:
                error = "An account with that email already exists."
            else:
                sign_in_customer(customer_id)
                return redirect(url_for("customer_orders"))
    return render_template("customer_auth.html", mode="register", error=error, name=name,
                           email=email, csrf_token=csrf_token())


@app.route("/sign-in", methods=["GET", "POST"])
def customer_login():
    if session.get("customer_id"):
        return redirect(url_for("customer_orders"))
    error = None
    email = ""
    if request.method == "POST":
        check_csrf()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        customer = None
        if len(email) <= 254 and len(password) <= 128:
            with database_connection() as connection:
                customer = connection.execute(
                    "SELECT id, password_hash FROM customers WHERE email = ?", (email,)
                ).fetchone()
        if customer and check_password_hash(customer["password_hash"], password):
            sign_in_customer(customer["id"])
            return redirect(url_for("customer_orders"))
        error = "Incorrect email or password."
    return render_template("customer_auth.html", mode="login", error=error, name="",
                           email=email, csrf_token=csrf_token())


@app.post("/sign-out")
def customer_logout():
    check_csrf()
    session.pop("customer_id", None)
    session.pop("csrf_token", None)
    return redirect(url_for("home"))


def valid_phone(phone):
    return (len(phone) <= 25 and bool(re.fullmatch(r"[+0-9 ()-]+", phone))
            and 10 <= len(re.sub(r"\D", "", phone)) <= 15)


@app.route("/profile", methods=["GET", "POST"])
def customer_profile():
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    error = None
    if request.method == "POST":
        check_csrf()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        if phone and not valid_phone(phone):
            error = "Enter a valid phone number with 10 to 15 digits."
        elif address and not 5 <= len(address) <= 500:
            error = "Enter an address between 5 and 500 characters."
        else:
            with database_connection() as connection:
                connection.execute("UPDATE customers SET phone = ?, address = ? WHERE id = ?",
                                   (phone, address, customer["id"]))
            flash("Delivery details saved.")
            return redirect(url_for("customer_profile"))
        customer.update(phone=phone, address=address)
    return render_template("customer_profile.html", customer=customer, error=error, csrf_token=csrf_token())


def delivery_addresses(customer_id):
    with database_connection() as connection:
        return [dict(row) for row in connection.execute(
            "SELECT id, label, address FROM delivery_addresses WHERE customer_id = ? ORDER BY id",
            (customer_id,)
        )]


@app.route("/delivery-addresses", methods=["GET", "POST"])
def manage_addresses():
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    if request.method == "POST":
        check_csrf()
        label = request.form.get("label", "").strip()
        address = request.form.get("address", "").strip()
        if not 1 <= len(label) <= 30 or not 5 <= len(address) <= 500:
            flash("Enter a label and an address between 5 and 500 characters.")
        else:
            with database_connection() as connection:
                count = connection.execute("SELECT COUNT(*) FROM delivery_addresses WHERE customer_id = ?",
                                           (customer["id"],)).fetchone()[0]
                if count >= 5:
                    flash("You can save up to five addresses.")
                else:
                    cursor = connection.execute(
                        "INSERT OR IGNORE INTO delivery_addresses (customer_id, label, address) VALUES (?, ?, ?)",
                        (customer["id"], label, address))
                    flash("Address saved." if cursor.rowcount else "This address is already saved.")
        return redirect(url_for("manage_addresses"))
    return render_template("delivery_addresses.html", addresses=delivery_addresses(customer["id"]),
                           csrf_token=csrf_token())


@app.post("/delivery-addresses/<int:address_id>/remove")
def remove_address(address_id):
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    check_csrf()
    with database_connection() as connection:
        connection.execute("DELETE FROM delivery_addresses WHERE id = ? AND customer_id = ?",
                           (address_id, customer["id"]))
    flash("Address removed if it was in your address book.")
    return redirect(url_for("manage_addresses"))


def saved_restaurant_names(customer_id):
    with database_connection() as connection:
        return {row["restaurant"] for row in connection.execute(
            "SELECT restaurant FROM saved_restaurants WHERE customer_id = ?", (customer_id,)
        )}


@app.get("/saved-restaurants")
def saved_restaurants():
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    saved = saved_restaurant_names(customer["id"])
    with database_connection() as connection:
        cards = [card for card in discovery_cards(connection) if card["name"] in saved]
    return render_template("saved_restaurants.html", cards=cards, csrf_token=csrf_token())


@app.post("/saved-restaurants/update")
def update_saved_restaurant():
    customer = current_customer()
    if not customer:
        if request.is_json:
            return jsonify(error="Sign in to save restaurants."), 401
        return redirect(url_for("customer_login"))
    check_csrf()
    data = request.get_json(silent=True) if request.is_json else request.form
    with database_connection() as connection:
        catalog = restaurant_catalog(connection)
    if not data or not isinstance(data.get("restaurant"), str) or data["restaurant"] not in catalog:
        abort(400, "Unknown restaurant.")
    if data.get("saved") not in ("0", "1"):
        abort(400, "Invalid saved state.")
    name = data["restaurant"]
    saved = data["saved"] == "1"
    with database_connection() as connection:
        if saved:
            connection.execute("INSERT OR IGNORE INTO saved_restaurants (customer_id, restaurant) VALUES (?, ?)",
                               (customer["id"], name))
        else:
            connection.execute("DELETE FROM saved_restaurants WHERE customer_id = ? AND restaurant = ?",
                               (customer["id"], name))
    if request.is_json:
        return jsonify(saved=saved)
    destination = "saved_restaurants" if data.get("return_to") == "saved" else "home"
    return redirect(url_for(destination))


@app.get("/my-orders")
def customer_orders():
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    with database_connection() as connection:
        orders = [dict(row) for row in connection.execute(
            """SELECT order_id, status, total, created_at, scheduled_for FROM orders
               WHERE customer_id = ? ORDER BY created_at DESC, rowid DESC""", (customer["id"],)
        )]
    return render_template("customer_orders.html", customer=customer, orders=orders,
                           csrf_token=csrf_token())


@app.get("/my-orders/<order_id>")
def customer_order_details(order_id):
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    with database_connection() as connection:
        row = connection.execute(
            """SELECT order_id, customer_name, phone, address, subtotal, delivery_fee, total, status, created_at,
                      discount, coupon, delivery_instructions, scheduled_for, payment_method, payment_status
               FROM orders WHERE order_id = ? AND customer_id = ?""",
            (order_id, customer["id"]),
        ).fetchone()
        if not row:
            abort(404, "Order not found.")
        order = dict(row)
        items = [dict(item) for item in connection.execute(
            "SELECT name, price, quantity FROM order_items WHERE order_id = ? ORDER BY id", (order_id,)
        )]
        review_row = connection.execute(
            "SELECT rating, comment, created_at FROM order_reviews WHERE order_id = ?", (order_id,)
        ).fetchone()
    review = dict(review_row) if review_row else None
    return render_template("customer_order_details.html", order=order, items=items, review=review,
                           csrf_token=csrf_token())


@app.post("/my-orders/<order_id>/cancel")
def cancel_order(order_id):
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    check_csrf()
    with database_connection() as connection:
        row = connection.execute("SELECT status, payment_method, payment_status FROM orders WHERE order_id = ? AND customer_id = ?",
                                 (order_id, customer["id"])).fetchone()
        if not row:
            abort(404, "Order not found.")
        if row["payment_method"] == "online" and row["payment_status"] == "paid":
            flash("Contact the restaurant to arrange a refund before cancelling.")
        elif row["status"] != "Pending":
            flash("Only pending orders can be cancelled.")
        else:
            connection.execute("UPDATE orders SET status = 'Cancelled' WHERE order_id = ? AND customer_id = ?",
                               (order_id, customer["id"]))
            flash("Order cancelled.")
    return redirect(url_for("customer_order_details", order_id=order_id))


@app.post("/my-orders/<order_id>/review")
def submit_review(order_id):
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    check_csrf()
    rating = request.form.get("rating", "")
    comment = request.form.get("comment", "").strip()
    if rating not in ("1", "2", "3", "4", "5") or len(comment) > 500:
        flash("Choose a rating from 1 to 5 and keep feedback within 500 characters.")
        return redirect(url_for("customer_order_details", order_id=order_id))
    with database_connection() as connection:
        order = connection.execute(
            "SELECT status FROM orders WHERE order_id = ? AND customer_id = ?",
            (order_id, customer["id"]),
        ).fetchone()
        if not order:
            abort(404, "Order not found.")
        if order["status"] != "Delivered":
            abort(400, "Only delivered orders can be reviewed.")
        existing = connection.execute("SELECT 1 FROM order_reviews WHERE order_id = ?", (order_id,)).fetchone()
        if existing:
            flash("This order has already been reviewed.")
        else:
            connection.execute("INSERT INTO order_reviews (order_id, rating, comment) VALUES (?, ?, ?)",
                               (order_id, int(rating), comment))
            flash("Thank you for your review.")
    return redirect(url_for("customer_order_details", order_id=order_id))


@app.post("/my-orders/<order_id>/reorder")
def reorder(order_id):
    customer = current_customer()
    if not customer:
        return jsonify(error="Please sign in to reorder."), 401
    check_csrf()
    with database_connection() as connection:
        order = connection.execute(
            "SELECT order_id FROM orders WHERE order_id = ? AND customer_id = ?",
            (order_id, customer["id"]),
        ).fetchone()
        if not order:
            return jsonify(error="Order not found."), 404
        unavailable = unavailable_items(connection)
        prices = current_prices(connection)
        previous = connection.execute(
            "SELECT name, quantity FROM order_items WHERE order_id = ? ORDER BY id", (order_id,)
        ).fetchall()
    items = [{"name": item["name"], "quantity": item["quantity"], "price": prices[item["name"]]}
             for item in previous if item["name"] in prices and item["name"] not in unavailable]
    if not items:
        return jsonify(error="These items are no longer available."), 400
    return jsonify(items=items, skipped=len(previous) - len(items))


def find_tracking_order(reference, phone):
    digits = re.sub(r"[^0-9]", "", phone)
    if not re.fullmatch(r"[A-F0-9]{10}", reference) or not 10 <= len(digits) <= 15:
        return None
    with database_connection() as connection:
        order = connection.execute(
            "SELECT order_id, phone, status, created_at FROM orders WHERE order_id = ?",
            (reference,),
        ).fetchone()
    stored_digits = re.sub(r"[^0-9]", "", order["phone"]) if order else ""
    if order and hmac.compare_digest(stored_digits, digits):
        return {key: order[key] for key in ("order_id", "status", "created_at")}
    return None


@app.route("/track-order", methods=["GET", "POST"])
def track_order():
    result = None
    error = None
    reference = ""
    phone = ""
    if request.method == "POST":
        check_csrf()
        reference = request.form.get("order_id", "").strip().upper()
        phone = request.form.get("phone", "").strip()
        result = find_tracking_order(reference, phone)
        if not result:
            error = "Order not found. Check your reference and phone number."
    return render_template("track_order.html", result=result, error=error, phone=phone if result else "",
                           reference=reference, statuses=STATUSES, csrf_token=csrf_token())


@app.post("/track-order/status")
def tracking_status():
    check_csrf()
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("order_id"), str) or not isinstance(data.get("phone"), str):
        return jsonify(error="Invalid tracking details."), 400
    result = find_tracking_order(data["order_id"].strip().upper(), data["phone"].strip())
    if not result:
        return jsonify(error="Order not found."), 404
    result["location"] = current_courier_location(result["order_id"]) if result["status"] == "Out for delivery" else None
    return jsonify(result)


@app.route("/")
def home():
    with database_connection() as connection:
        unavailable = unavailable_items(connection)
        prices = current_prices(connection)
        catalog = restaurant_catalog(connection)
        cards = discovery_cards(connection)
        veg = {row[0] for row in connection.execute("SELECT name FROM partner_items WHERE vegetarian = 1")}
    menu = menu_with_prices(prices, unavailable, catalog, veg)
    customer = current_customer()
    saved = saved_restaurant_names(customer["id"]) if customer else set()
    return render_template("index.html", restaurants=menu, delivery_fee=DELIVERY_FEE,
                           cards=cards, saved=saved, offers=OFFERS, customer=customer, payments_enabled=payments_configured(),
                           addresses=delivery_addresses(customer["id"]) if customer else [],
                           csrf_token=csrf_token())


def parse_order_items(items):
    prices = known_prices()
    if not isinstance(items, list) or not 1 <= len(items) <= len(prices):
        raise ValueError("Your cart must contain valid menu items.")
    result = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid cart item.")
        name, quantity = item.get("name"), item.get("quantity")
        if (not isinstance(name, str) or name not in prices or name in seen
                or type(quantity) is not int or not 1 <= quantity <= 99):
            raise ValueError("Invalid cart item or quantity.")
        seen.add(name)
        result.append({"name": name, "quantity": quantity, "price": prices[name]})
    return result


@app.post("/offers/quote")
def offer_quote():
    check_csrf()
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("coupon"), str):
        return jsonify(error="Enter an offer code."), 400
    code = data["coupon"].strip().upper()
    if not code:
        return jsonify(error="Enter an offer code."), 400
    try:
        items = parse_order_items(data.get("items"))
        with database_connection() as connection:
            prices = current_prices(connection)
            if any(item["name"] in unavailable_items(connection) for item in items):
                return jsonify(error="An item in your cart is sold out."), 409
        subtotal = sum(prices[item["name"]] * item["quantity"] for item in items)
        discount = calculate_discount(code, subtotal)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(coupon=code, discount=discount, subtotal=subtotal)


def parse_partner_menu(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not 1 <= len(lines) <= 20:
        raise ValueError("Enter between 1 and 20 menu items.")
    items = []
    seen = set()
    for line in lines:
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 4:
            raise ValueError("Use Dish | Price | veg or nonveg | Description for each line.")
        name, price, kind, description = parts
        if (not 1 <= len(name) <= 80 or name.casefold() in seen or not re.fullmatch(r"[0-9]{1,6}", price)
                or not 1 <= int(price) <= 100000 or kind.lower() not in ("veg", "nonveg")
                or not 1 <= len(description) <= 200):
            raise ValueError("Check each dish name, price, dietary label and description.")
        seen.add(name.casefold())
        items.append(dict(name=name, price=int(price), vegetarian=kind.lower() == "veg", description=description))
    return items


def partner_conflicts(connection, name, items):
    catalog = restaurant_catalog(connection)
    existing_names = {key.casefold() for key in catalog}
    existing_items = {key.casefold() for key in current_prices(connection)}
    return name.casefold() in existing_names or any(item["name"].casefold() in existing_items for item in items)


@app.route("/partners", methods=["GET", "POST"])
def partner_portal():
    customer = current_customer()
    if not customer:
        return render_template("partner_portal.html", customer=None, applications=[], restaurant=None,
                               items=[], csrf_token=csrf_token())
    if request.method == "POST":
        check_csrf()
        name = request.form.get("name", "").strip()
        cuisine = request.form.get("cuisine", "").strip()
        address = request.form.get("address", "").strip()
        try:
            if not 2 <= len(name) <= 80 or not 2 <= len(cuisine) <= 30 or not 5 <= len(address) <= 500:
                raise ValueError("Enter a restaurant name, cuisine and full address.")
            items = parse_partner_menu(request.form.get("menu", ""))
            with database_connection() as connection:
                existing = connection.execute(
                    "SELECT 1 FROM partner_applications WHERE customer_id = ? AND status IN ('Pending', 'Approved')",
                    (customer["id"],)).fetchone()
                if existing:
                    raise ValueError("You already have a pending or approved application.")
                if partner_conflicts(connection, name, items):
                    raise ValueError("Restaurant and dish names must be unique in QuickBite.")
                connection.execute(
                    "INSERT INTO partner_applications (customer_id, name, cuisine, address, menu_json) VALUES (?, ?, ?, ?, ?)",
                    (customer["id"], name, cuisine, address, json.dumps(items)))
            flash("Application submitted for review.")
        except ValueError as error:
            flash(str(error))
        return redirect(url_for("partner_portal"))
    with database_connection() as connection:
        applications = [dict(row) for row in connection.execute(
            "SELECT id, name, status FROM partner_applications WHERE customer_id = ? ORDER BY id DESC", (customer["id"],))]
        restaurant = connection.execute("""SELECT r.id, r.name FROM partner_restaurants r
            JOIN partner_applications a ON a.id = r.application_id WHERE a.customer_id = ?""", (customer["id"],)).fetchone()
        items = []
        partner_orders = []
        if restaurant:
            prices = current_prices(connection)
            unavailable = unavailable_items(connection)
            items = [{**dict(row), "price": prices[row["name"]], "available": row["name"] not in unavailable}
                     for row in connection.execute("SELECT * FROM partner_items WHERE restaurant_id = ?", (restaurant["id"],))]
            partner_orders = [dict(row) for row in connection.execute("""
                SELECT o.order_id, o.status, o.scheduled_for, i.name, i.quantity
                FROM orders o JOIN order_items i ON i.order_id = o.order_id
                JOIN partner_items p ON p.name = i.name
                WHERE p.restaurant_id = ? AND o.status != 'Cancelled'
                  AND (o.payment_method = 'cash' OR o.payment_status = 'paid')
                ORDER BY o.created_at DESC, o.rowid DESC LIMIT 100
            """, (restaurant["id"],))]
    return render_template("partner_portal.html", customer=customer, applications=applications,
                           restaurant=restaurant, items=items, partner_orders=partner_orders, csrf_token=csrf_token())


@app.post("/partners/menu")
def partner_menu_update():
    customer = current_customer()
    if not customer:
        return redirect(url_for("customer_login"))
    check_csrf()
    name = request.form.get("name", "")
    price = request.form.get("price", "")
    available = request.form.get("available", "")
    if not re.fullmatch(r"[0-9]{1,6}", price) or not 1 <= int(price) <= 100000 or available not in ("0", "1"):
        abort(400, "Invalid menu update.")
    with database_connection() as connection:
        owned = connection.execute("""SELECT i.name FROM partner_items i
            JOIN partner_restaurants r ON r.id = i.restaurant_id
            JOIN partner_applications a ON a.id = r.application_id
            WHERE a.customer_id = ? AND i.name = ?""", (customer["id"], name)).fetchone()
        if not owned:
            abort(404, "Menu item not found.")
        connection.execute("INSERT INTO menu_prices (name, price) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET price = excluded.price",
                           (owned["name"], int(price)))
        connection.execute("""INSERT INTO menu_availability (name, available) VALUES (?, ?)
            ON CONFLICT(name) DO UPDATE SET available = excluded.available""", (owned["name"], int(available)))
    flash("Menu updated.")
    return redirect(url_for("partner_portal"))


@app.get("/admin/partners")
def partner_applications():
    access = require_admin()
    if access is not None:
        return access
    with database_connection() as connection:
        applications = [{**dict(row), "menu": json.loads(row["menu_json"])} for row in connection.execute(
            """SELECT a.*, c.email FROM partner_applications a JOIN customers c ON c.id = a.customer_id
               ORDER BY a.id DESC""")]
    return render_template("partner_applications.html", applications=applications, csrf_token=csrf_token())


@app.post("/admin/partners/<int:application_id>")
def review_partner(application_id):
    access = require_admin()
    if access is not None:
        return access
    check_csrf()
    action = request.form.get("action")
    if action not in ("approve", "reject"):
        abort(400)
    with database_connection() as connection:
        application = connection.execute("SELECT * FROM partner_applications WHERE id = ?", (application_id,)).fetchone()
        if not application or application["status"] != "Pending":
            abort(409, "Application is no longer pending.")
        if action == "approve":
            items = json.loads(application["menu_json"])
            if partner_conflicts(connection, application["name"], items):
                flash("Names conflict with an existing restaurant or menu item.")
                return redirect(url_for("partner_applications"))
            cursor = connection.execute(
                "INSERT INTO partner_restaurants (application_id, name, cuisine, address) VALUES (?, ?, ?, ?)",
                (application_id, application["name"], application["cuisine"], application["address"]))
            connection.executemany(
                "INSERT INTO partner_items (name, restaurant_id, description, price, vegetarian) VALUES (?, ?, ?, ?, ?)",
                [(item["name"], cursor.lastrowid, item["description"], item["price"], int(item["vegetarian"])) for item in items])
        connection.execute("UPDATE partner_applications SET status = ? WHERE id = ?",
                           ("Approved" if action == "approve" else "Rejected", application_id))
    flash("Application reviewed.")
    return redirect(url_for("partner_applications"))


@app.post("/admin/orders/<order_id>/courier-share")
def create_courier_share(order_id):
    access = require_admin()
    if access is not None:
        return access
    check_csrf()
    token = secrets.token_urlsafe(32)
    with database_connection() as connection:
        order = connection.execute("SELECT status FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if not order or order["status"] not in ("Preparing", "Out for delivery"):
            abort(409, "Courier sharing is available for active deliveries.")
        connection.execute("""INSERT OR REPLACE INTO courier_shares (order_id, token_hash, expires_at)
            VALUES (?, ?, ?)""", (order_id, hashlib.sha256(token.encode()).hexdigest(),
                                   (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()))
    link = url_for("courier_page", _external=True) + "#" + token
    return render_template("courier_link.html", link=link)


@app.post("/admin/orders/<order_id>/courier-revoke")
def revoke_courier_share(order_id):
    access = require_admin()
    if access is not None:
        return access
    check_csrf()
    with database_connection() as connection:
        connection.execute("DELETE FROM courier_shares WHERE order_id = ?", (order_id,))
    flash("Courier sharing link revoked.")
    return redirect(url_for("admin_orders"))


@app.get("/courier")
def courier_page():
    response = app.make_response(render_template("courier.html"))
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.post("/courier/location")
def courier_location():
    token = request.headers.get("X-Courier-Token", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        abort(403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    stop = data.get("stop") is True
    lat, lon, accuracy = data.get("latitude"), data.get("longitude"), data.get("accuracy")
    if not stop and (any(type(v) not in (int, float) for v in (lat, lon, accuracy))
                     or not -90 <= lat <= 90 or not -180 <= lon <= 180 or not 0 <= accuracy <= 10000):
        abort(400, "Invalid location.")
    now = datetime.now(timezone.utc)
    with database_connection() as connection:
        share = connection.execute("""SELECT s.*, o.status FROM courier_shares s JOIN orders o ON o.order_id = s.order_id
            WHERE token_hash = ?""", (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        if not share or datetime.fromisoformat(share["expires_at"]) <= now or share["status"] not in ("Preparing", "Out for delivery"):
            abort(403)
        if stop:
            connection.execute("UPDATE courier_shares SET latitude = NULL, longitude = NULL, accuracy = NULL, updated_at = NULL WHERE order_id = ?",
                               (share["order_id"],))
        else:
            connection.execute("UPDATE courier_shares SET latitude = ?, longitude = ?, accuracy = ?, updated_at = ? WHERE order_id = ?",
                               (lat, lon, accuracy, now.isoformat(), share["order_id"]))
    return jsonify(ok=True)


def current_courier_location(order_id):
    with database_connection() as connection:
        share = connection.execute("SELECT * FROM courier_shares WHERE order_id = ?", (order_id,)).fetchone()
    now = datetime.now(timezone.utc)
    if (not share or not share["updated_at"] or datetime.fromisoformat(share["expires_at"]) <= now
            or now - datetime.fromisoformat(share["updated_at"]) > timedelta(minutes=2)):
        return None
    return {"latitude": share["latitude"], "longitude": share["longitude"], "accuracy": share["accuracy"]}


@app.get("/delivery-slots")
def delivery_slots():
    response = jsonify(slots=available_delivery_slots(), timezone="IST")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/place-order")
def place_order():
    if session.get("customer_id"):
        check_csrf()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Please provide valid order details."), 400

    def field(key):
        value = data.get(key)
        return value.strip() if isinstance(value, str) else ""

    name, phone, address = field("name"), field("phone"), field("address")
    if not 1 <= len(name) <= 100:
        return jsonify(error="Enter a customer name (up to 100 characters)."), 400
    if not valid_phone(phone):
        return jsonify(error="Enter a valid phone number with 10 to 15 digits."), 400
    if not 5 <= len(address) <= 500:
        return jsonify(error="Enter a delivery address (5 to 500 characters)."), 400

    try:
        order_items = parse_order_items(data.get("items"))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except (sqlite3.Error, OSError):
        app.logger.exception("Could not load menu")
        return jsonify(error="Your order could not be saved. Please try again."), 503
    try:
        scheduled_for = validate_scheduled_time(data.get("scheduled_for"))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    payment_method = data.get("payment_method", "cash")
    if payment_method not in ("cash", "online"):
        return jsonify(error="Choose a valid payment method."), 400
    if payment_method == "online" and not payments_configured():
        return jsonify(error="Online payments are not configured."), 503
    coupon = field("coupon").upper()
    instructions = field("delivery_instructions")
    if len(coupon) > 30 or len(instructions) > 300:
        return jsonify(error="Offer code or delivery instructions are too long."), 400
    subtotal = sum(item["price"] * item["quantity"] for item in order_items)

    order = dict(order_id=uuid.uuid4().hex[:10].upper(), name=name, phone=phone,
                 address=address, items=order_items, subtotal=subtotal,
                 delivery_fee=DELIVERY_FEE, total=subtotal + DELIVERY_FEE,
                 coupon=coupon, delivery_instructions=instructions, scheduled_for=scheduled_for,
                 payment_method=payment_method)
    try:
        save_order(order, data.get("expected_subtotal"))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except PriceChanged:
        return jsonify(error="Menu prices changed. Refresh the page to review your cart."), 409
    except ItemUnavailable:
        return jsonify(error="An item in your cart is sold out. Remove it and try again."), 409
    except (sqlite3.Error, OSError):
        app.logger.exception("Could not save order")
        return jsonify(error="Your order could not be saved. Please try again."), 503
    if payment_method == "online":
        gateway = payment_gateway()
        try:
            remote = gateway.create_order(order["total"] * 100, order["order_id"])
            gateway_id = remote.get("id", "")
            if not re.fullmatch(r"order_[A-Za-z0-9]+", gateway_id):
                raise GatewayError("Invalid payment order.")
            with database_connection() as connection:
                connection.execute("UPDATE orders SET gateway_order_id = ? WHERE order_id = ?",
                                   (gateway_id, order["order_id"]))
            order["checkout"] = {"key": app.config["RAZORPAY_KEY_ID"], "order_id": gateway_id,
                                  "amount": order["total"] * 100, "currency": "INR"}
        except GatewayError:
            with database_connection() as connection:
                connection.execute("UPDATE orders SET status = 'Cancelled', payment_status = 'failed' WHERE order_id = ?",
                                   (order["order_id"],))
            return jsonify(error="Could not start online payment. Please try again."), 503
    return jsonify(order), 200


def payments_configured():
    return bool(app.config["RAZORPAY_KEY_ID"] and app.config["RAZORPAY_KEY_SECRET"])


def payment_gateway():
    return RazorpayGateway(app.config["RAZORPAY_KEY_ID"], app.config["RAZORPAY_KEY_SECRET"])


def record_captured_payment(entity):
    if not isinstance(entity, dict) or entity.get("status") != "captured" or entity.get("currency") != "INR":
        return False
    payment_id, gateway_id = entity.get("id"), entity.get("order_id")
    if (not isinstance(payment_id, str) or not re.fullmatch(r"pay_[A-Za-z0-9]+", payment_id)
            or not isinstance(gateway_id, str) or type(entity.get("amount")) is not int):
        return False
    with database_connection() as connection:
        order = connection.execute("SELECT order_id, total, status, payment_id FROM orders WHERE gateway_order_id = ?",
                                   (gateway_id,)).fetchone()
        if not order or entity["amount"] != order["total"] * 100:
            return False
        if order["payment_id"] and order["payment_id"] != payment_id:
            return False
        status = "review" if order["status"] == "Cancelled" else "paid"
        connection.execute("UPDATE orders SET payment_id = ?, payment_status = ? WHERE order_id = ?",
                           (payment_id, status, order["order_id"]))
    return status


@app.post("/payments/verify")
def verify_payment():
    check_csrf()
    data = request.get_json(silent=True)
    if not payments_configured() or not isinstance(data, dict):
        return jsonify(error="Payment verification unavailable."), 503
    local_id, payment_id, signature = data.get("order_id"), data.get("payment_id"), data.get("signature")
    if (not isinstance(local_id, str) or not isinstance(payment_id, str)
            or not re.fullmatch(r"pay_[A-Za-z0-9]+", payment_id)):
        return jsonify(error="Invalid payment details."), 400
    with database_connection() as connection:
        order = connection.execute("SELECT gateway_order_id FROM orders WHERE order_id = ? AND payment_method = 'online'",
                                   (local_id,)).fetchone()
    if not order or not order["gateway_order_id"]:
        return jsonify(error="Order not found."), 404
    message = (order["gateway_order_id"] + "|" + payment_id).encode()
    if not signature_matches(app.config["RAZORPAY_KEY_SECRET"], message, signature):
        return jsonify(error="Invalid payment signature."), 400
    try:
        entity = payment_gateway().payment(payment_id)
    except GatewayError:
        return jsonify(error="Payment verification is temporarily unavailable."), 503
    if entity.get("order_id") != order["gateway_order_id"] or entity.get("id") != payment_id:
        return jsonify(error="Payment does not match this order."), 400
    state = record_captured_payment(entity)
    if state != "paid":
        return jsonify(status="pending"), 202
    return jsonify(status="paid")


@app.post("/payments/razorpay-webhook")
def razorpay_webhook():
    raw = request.get_data()
    if not signature_matches(app.config["RAZORPAY_WEBHOOK_SECRET"], raw,
                             request.headers.get("X-Razorpay-Signature", "")):
        abort(400, "Invalid webhook signature.")
    event = request.get_json(silent=True)
    if not isinstance(event, dict):
        abort(400, "Invalid webhook.")
    if event.get("event") == "payment.captured":
        entity = event.get("payload", {}).get("payment", {}).get("entity", {})
        if not record_captured_payment(entity):
            return jsonify(error="Payment could not be matched."), 409
    return jsonify(ok=True)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=False)
