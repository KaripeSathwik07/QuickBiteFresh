import tempfile
import unittest
from pathlib import Path
from app import app, database_connection


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        old = app.config["DATABASE"]
        self.addCleanup(app.config.__setitem__, "DATABASE", old)
        app.config["DATABASE"] = str(Path(self.tempdir.name) / "test.sqlite3")
        self.client = app.test_client()
        response = self.client.post("/place-order", json={
            "name": "Asha", "phone": "+91 98765 43210", "address": "Park Road",
            "items": [{"name": "Chicken Biryani", "quantity": 1}],
        })
        self.order_id = response.get_json()["order_id"]
        with database_connection() as connection:
            connection.execute("UPDATE orders SET status = 'Delivered' WHERE order_id = ?", (self.order_id,))
        self.client.get("/track-order")
        with self.client.session_transaction() as session:
            self.token = session["csrf_token"]

    def test_matching_details_show_status(self):
        page = self.client.post("/track-order", data={
            "order_id": self.order_id.lower(), "phone": "919876543210", "csrf_token": self.token,
        })
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Delivered", page.data)
        self.assertNotIn(b"Park Road", page.data)
        self.assertEqual(page.headers["Cache-Control"], "no-store")

    def test_wrong_phone_and_reference_do_not_reveal_status(self):
        for reference, phone in ((self.order_id, "1234567890"), ("0000000000", "919876543210")):
            page = self.client.post("/track-order", data={
                "order_id": reference, "phone": phone, "csrf_token": self.token,
            })
            self.assertIn(b"Order not found", page.data)
            self.assertNotIn(b"Current status", page.data)

    def test_csrf_required(self):
        self.assertEqual(self.client.post("/track-order", data={"order_id": self.order_id}).status_code, 400)

    def test_cancelled_order(self):
        with database_connection() as connection:
            connection.execute("UPDATE orders SET status = 'Cancelled' WHERE order_id = ?", (self.order_id,))
        page = self.client.post("/track-order", data={
            "order_id": self.order_id, "phone": "919876543210", "csrf_token": self.token,
        })
        self.assertIn(b"has been cancelled", page.data)


if __name__ == "__main__":
    unittest.main()
