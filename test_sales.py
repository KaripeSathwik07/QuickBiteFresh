import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from app import app, database_connection


class SalesReportTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        old = {key: app.config[key] for key in ("DATABASE", "ADMIN_PASSWORD")}
        self.addCleanup(app.config.update, old)
        app.config.update(DATABASE=str(Path(self.tempdir.name) / "test.sqlite3"), ADMIN_PASSWORD="test-password")
        self.client = app.test_client()
        self.client.get("/admin/login")
        with self.client.session_transaction() as session:
            token = session["csrf_token"]
        self.client.post("/admin/login", data={"password": "test-password", "csrf_token": token})
        local = timezone(timedelta(hours=5, minutes=30))
        midnight = datetime.now(local).replace(hour=0, minute=0, second=0, microsecond=0)
        def utc_text(date):
            return date.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        with database_connection() as connection:
            for ref, status, total, date in (
                ("A", "Delivered", 480, midnight + timedelta(minutes=1)),
                ("B", "Cancelled", 999, midnight),
                ("C", "Pending", 999, midnight),
                ("D", "Delivered", 260, midnight - timedelta(days=40)),
            ):
                connection.execute(
                    """INSERT INTO orders (order_id, customer_name, phone, address, subtotal, delivery_fee,
                       total, status, created_at) VALUES (?, 'Test', '9876543210', 'Park Road', ?, 40, ?, ?, ?)""",
                    (ref, total - 40, total, status, utc_text(date)),
                )
                connection.execute("INSERT INTO order_items (order_id, name, price, quantity) VALUES (?, ?, ?, ?)",
                                   (ref, "Chicken Biryani" if ref != "D" else "Old Dish", total - 40, 1))

    def test_report_periods_and_statuses(self):
        recent = self.client.get("/admin/sales?period=7")
        self.assertEqual(recent.status_code, 200)
        self.assertIn(b"Chicken Biryani", recent.data)
        self.assertIn("₹480".encode(), recent.data)
        self.assertNotIn(b"Old Dish", recent.data)
        self.assertNotIn("₹999".encode(), recent.data)
        all_time = self.client.get("/admin/sales?period=all")
        self.assertIn(b"Old Dish", all_time.data)
        self.assertIn("₹740".encode(), all_time.data)
        self.assertEqual(all_time.headers["Cache-Control"], "no-store")

    def test_report_requires_admin_and_valid_period(self):
        self.assertEqual(app.test_client().get("/admin/sales").status_code, 302)
        self.assertEqual(self.client.get("/admin/sales?period=bad").status_code, 400)


if __name__ == "__main__":
    unittest.main()
