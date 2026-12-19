import sqlite3
from contextlib import closing
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from app import app, available_delivery_slots, validate_scheduled_time, INDIA_TIME, database_connection


class ScheduledDeliveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        old = {key: app.config[key] for key in ("DATABASE", "ADMIN_PASSWORD")}
        self.addCleanup(app.config.update, old)
        app.config.update(DATABASE=str(Path(directory.name) / "test.sqlite3"), ADMIN_PASSWORD="test-password")
        self.client = app.test_client()
        self.order = {"name": "Asha", "phone": "9876543210", "address": "Park Road",
                      "items": [{"name": "Chicken Biryani", "quantity": 1}]}

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def test_slots_are_valid_half_hour_ist_times(self):
        now = datetime(2026, 12, 19, 12, 7, 32, tzinfo=timezone.utc)
        slots = available_delivery_slots(now)
        self.assertGreater(len(slots), 300)
        for slot in slots:
            value = validate_scheduled_time(slot["value"], now)
            local = datetime.fromisoformat(value).astimezone(INDIA_TIME)
            self.assertIn(local.minute, (0, 30))
            self.assertGreaterEqual(local, now + timedelta(hours=1))
            self.assertLessEqual(local, now + timedelta(days=7))
        self.assertEqual(slots[0]["value"], sorted(slot["value"] for slot in slots)[0])

    def test_invalid_and_expired_times_are_rejected(self):
        for value in ("bad", "2026-12-19T12:00", "2000-01-01T00:00+00:00",
                      "9999-12-31T23:59-12:00", 123):
            with self.subTest(value=value):
                response = self.client.post("/place-order", json={**self.order, "scheduled_for": value})
                self.assertEqual(response.status_code, 400)

    def test_schedule_saved_and_visible_to_customer_and_admin(self):
        self.client.get("/register")
        self.client.post("/register", data={"name": "Asha", "email": "asha@example.com",
                         "password": "a long test password", "csrf_token": self.token()})
        slots = self.client.get("/delivery-slots").get_json()["slots"]
        response = self.client.post("/place-order", json={**self.order, "scheduled_for": slots[0]["value"]},
                                    headers={"X-CSRF-Token": self.token()})
        self.assertEqual(response.status_code, 200)
        order = response.get_json()
        self.assertEqual(order["scheduled_for"], slots[0]["value"])
        self.assertIn(b"IST", self.client.get("/my-orders/" + order["order_id"]).data)
        self.client.get("/admin/login")
        self.client.post("/admin/login", data={"password": "test-password", "csrf_token": self.token()})
        self.assertIn(b"IST", self.client.get("/admin").data)
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT scheduled_for FROM orders").fetchone()[0],
                             slots[0]["value"])

    def test_existing_database_upgrades_without_losing_orders(self):
        with closing(sqlite3.connect(app.config["DATABASE"])) as connection:
            connection.execute("""CREATE TABLE orders (order_id TEXT PRIMARY KEY, customer_name TEXT NOT NULL,
                phone TEXT NOT NULL, address TEXT NOT NULL, subtotal INTEGER NOT NULL, delivery_fee INTEGER NOT NULL,
                total INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            connection.execute("INSERT INTO orders (order_id, customer_name, phone, address, subtotal, delivery_fee, total) "
                               "VALUES ('ABCDEF1234', 'Asha', '9876543210', 'Park Road', 220, 40, 260)")
            connection.commit()
        with database_connection() as connection:
            row = connection.execute("SELECT order_id, scheduled_for FROM orders").fetchone()
            self.assertEqual(tuple(row), ("ABCDEF1234", ""))


if __name__ == "__main__":
    unittest.main()
