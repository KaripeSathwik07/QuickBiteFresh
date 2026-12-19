import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from app import app


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        config = {key: app.config[key] for key in ("DATABASE", "ADMIN_PASSWORD", "TESTING")}
        self.addCleanup(app.config.update, config)
        self.database = Path(self.tempdir.name) / "test.sqlite3"
        app.config.update(DATABASE=str(self.database), ADMIN_PASSWORD="test-password", TESTING=True)
        self.client = app.test_client()

    def login(self):
        self.client.get("/admin/login")
        with self.client.session_transaction() as session:
            token = session["csrf_token"]
        response = self.client.post("/admin/login", data={"password": "test-password", "csrf_token": token})
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def test_admin_is_protected(self):
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.post("/admin/orders/ABC/status", data={"status": "Delivered"}).status_code, 302)
        app.config["ADMIN_PASSWORD"] = ""
        self.assertEqual(self.client.get("/admin/login").status_code, 503)

    def test_login_and_csrf(self):
        self.assertEqual(self.client.post("/admin/login", data={"password": "test-password"}).status_code, 400)
        self.client.get("/admin/login")
        with self.client.session_transaction() as session:
            token = session["csrf_token"]
        self.client.post("/admin/login", data={"password": "wrong", "csrf_token": token})
        self.assertEqual(self.client.get("/admin").status_code, 302)
        token = self.login()
        self.assertEqual(self.client.get("/admin").status_code, 200)
        self.assertEqual(self.client.post("/admin/logout").status_code, 400)
        self.assertEqual(self.client.post("/admin/logout", data={"csrf_token": token}).status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_old_orders_migrate_and_status_updates(self):
        with closing(sqlite3.connect(self.database)) as connection:
            connection.executescript("""
                CREATE TABLE orders (
                    order_id TEXT PRIMARY KEY, customer_name TEXT NOT NULL,
                    phone TEXT NOT NULL, address TEXT NOT NULL, subtotal INTEGER NOT NULL,
                    delivery_fee INTEGER NOT NULL, total INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                INSERT INTO orders (order_id, customer_name, phone, address, subtotal, delivery_fee, total)
                VALUES ('OLD123', 'Asha', '9876543210', 'Park Road', 220, 40, 260);
            """)
        token = self.login()
        page = self.client.get("/admin")
        self.assertIn(b"OLD123", page.data)
        self.assertIn(b"Pending", page.data)
        self.assertEqual(self.client.post("/admin/orders/OLD123/status", data={"status": "Delivered"}).status_code, 400)
        self.assertEqual(self.client.post("/admin/orders/OLD123/status", data={"status": "Bad", "csrf_token": token}).status_code, 400)
        self.assertEqual(self.client.post("/admin/orders/MISSING/status", data={"status": "Delivered", "csrf_token": token}).status_code, 404)
        self.assertEqual(self.client.post("/admin/orders/OLD123/status", data={"status": "Delivered", "csrf_token": token}).status_code, 302)
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("SELECT status FROM orders WHERE order_id = 'OLD123'").fetchone()[0], "Delivered")

    def test_new_order_appears(self):
        response = self.client.post("/place-order", json={
            "name": "Asha", "phone": "9876543210", "address": "Park Road",
            "items": [{"name": "Chicken Biryani", "quantity": 1}],
        })
        order_id = response.get_json()["order_id"]
        self.login()
        page = self.client.get("/admin")
        self.assertIn(order_id.encode(), page.data)
        self.assertIn(b"Chicken Biryani", page.data)


if __name__ == "__main__":
    unittest.main()
