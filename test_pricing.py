import tempfile
import unittest
from pathlib import Path
from app import app, database_connection


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        old = {key: app.config[key] for key in ("DATABASE", "ADMIN_PASSWORD")}
        self.addCleanup(app.config.update, old)
        app.config.update(DATABASE=str(Path(self.tempdir.name) / "test.sqlite3"), ADMIN_PASSWORD="test-password")
        self.admin = app.test_client()
        self.admin.get("/admin/login")
        self.admin.post("/admin/login", data={"password": "test-password", "csrf_token": self.token(self.admin)})
        self.customer = app.test_client()
        self.order = {"name": "Asha", "phone": "9876543210", "address": "Park Road",
                      "items": [{"name": "Chicken Biryani", "quantity": 2}]}

    def token(self, client):
        with client.session_transaction() as session:
            return session["csrf_token"]

    def price(self, value, action="save"):
        return self.admin.post("/admin/menu/price", data={"name": "Chicken Biryani",
            "price": value, "action": action, "csrf_token": self.token(self.admin)})

    def test_price_updates_and_preserves_old_orders(self):
        first = self.customer.post("/place-order", json=self.order).get_json()
        self.assertEqual(first["subtotal"], 440)
        self.assertEqual(self.price("250").status_code, 302)
        self.assertIn(b'"price": 250', self.customer.get("/").data)
        self.assertEqual(self.customer.post("/place-order", json={**self.order, "expected_subtotal": 440}).status_code, 409)
        second = self.customer.post("/place-order", json={**self.order, "expected_subtotal": 500}).get_json()
        self.assertEqual(second["total"], 540)
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT price FROM order_items WHERE order_id = ?",
                                                (first["order_id"],)).fetchone()[0], 220)
        self.assertEqual(self.price("", "reset").status_code, 302)
        self.assertEqual(self.customer.post("/place-order", json=self.order).get_json()["subtotal"], 440)

    def test_price_validation_and_auth(self):
        for value in ("0", "-1", "1.5", "100001", ""):
            self.assertEqual(self.price(value).status_code, 400)
        self.assertEqual(self.admin.post("/admin/menu/price", data={"name": "Chicken Biryani", "price": "1"}).status_code, 400)
        self.assertEqual(self.customer.post("/admin/menu/price", data={"name": "Chicken Biryani", "price": "1"}).status_code, 302)
        self.assertEqual(self.admin.get("/admin/menu").status_code, 200)


if __name__ == "__main__":
    unittest.main()
