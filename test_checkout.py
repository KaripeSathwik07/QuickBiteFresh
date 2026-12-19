import unittest
import sqlite3
import tempfile
from pathlib import Path
from contextlib import closing
from app import app, DELIVERY_FEE


class CheckoutTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        previous_database = app.config["DATABASE"]
        self.addCleanup(app.config.__setitem__, "DATABASE", previous_database)
        self.database = Path(self.tempdir.name) / "test.sqlite3"
        app.config["DATABASE"] = str(self.database)
        self.client = app.test_client()
        self.order = {
            "name": "Asha Rao",
            "phone": "+91 98765 43210",
            "address": "12 Park Road, Hyderabad",
            "items": [{"name": "Chicken Biryani", "quantity": 2},
                      {"name": "Garlic Bread", "quantity": 1}],
        }

    def test_home_and_assets(self):
        for path in ("/", "/static/script.js", "/static/style.css"):
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, 200)
        self.assertIn(b"checkoutForm", self.client.get("/").data)

    def test_order_uses_server_prices(self):
        self.order["items"][0]["price"] = 1
        response = self.client.post("/place-order", json=self.order)
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["subtotal"], 569)
        self.assertEqual(result["total"], 569 + DELIVERY_FEE)
        self.assertTrue(result["order_id"])

    def test_order_is_saved(self):
        result = self.client.post("/place-order", json=self.order).get_json()
        with closing(sqlite3.connect(self.database)) as connection:
            row = connection.execute(
                "SELECT customer_name, phone, address, subtotal, delivery_fee, total FROM orders WHERE order_id = ?",
                (result["order_id"],),
            ).fetchone()
            self.assertEqual(row, ("Asha Rao", "+91 98765 43210", "12 Park Road, Hyderabad", 569, 40, 609))
            items = connection.execute(
                "SELECT name, price, quantity FROM order_items WHERE order_id = ? ORDER BY id",
                (result["order_id"],),
            ).fetchall()
            self.assertEqual(items, [("Chicken Biryani", 220, 2), ("Garlic Bread", 129, 1)])

    def test_invalid_order_is_not_saved(self):
        self.client.post("/place-order", json={**self.order, "name": ""})
        self.assertFalse(self.database.exists())

    def test_storage_failure_returns_error(self):
        app.config["DATABASE"] = self.tempdir.name
        with self.assertLogs(app.logger, level="ERROR"):
            response = self.client.post("/place-order", json=self.order)
        self.assertEqual(response.status_code, 503)

    def test_invalid_details_and_cart(self):
        for field, value in (("name", " "), ("phone", "123"), ("address", "abc"),
                             ("items", []), ("items", [{"name": "Unknown", "quantity": 1}]),
                             ("items", [{"name": "Garlic Bread", "quantity": -1}]),
                             ("items", [{"name": "Garlic Bread", "quantity": True}])):
            with self.subTest(field=field, value=value):
                self.assertEqual(self.client.post("/place-order", json={**self.order, field: value}).status_code, 400)

    def test_invalid_json(self):
        self.assertEqual(self.client.post("/place-order", data="bad").status_code, 400)


if __name__ == "__main__":
    unittest.main()
