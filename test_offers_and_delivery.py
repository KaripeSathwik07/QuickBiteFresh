import tempfile
import unittest
from pathlib import Path
from app import app, database_connection


class OffersAndDeliveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        old = app.config["DATABASE"]
        self.addCleanup(app.config.__setitem__, "DATABASE", old)
        app.config["DATABASE"] = str(Path(directory.name) / "test.sqlite3")
        self.client = app.test_client()
        self.client.get("/")
        self.order = {"name": "Asha", "phone": "9876543210", "address": "Park Road",
                      "items": [{"name": "Chicken Biryani", "quantity": 2}]}

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def register(self, email="asha@example.com"):
        self.client.get("/register")
        return self.client.post("/register", data={"name": "Asha", "email": email,
            "password": "a long test password", "csrf_token": self.token()})

    def quote(self, code):
        return self.client.post("/offers/quote", json={"coupon": code, "items": self.order["items"]},
                                headers={"X-CSRF-Token": self.token()})

    def test_offer_quote_and_server_total(self):
        self.assertEqual(self.quote("save10").get_json()["discount"], 44)
        self.assertEqual(self.quote("FLAT50").status_code, 400)
        self.assertEqual(self.quote("FAKE").status_code, 400)
        self.assertEqual(self.client.post("/offers/quote", json={}).status_code, 400)
        response = self.client.post("/place-order", json={**self.order, "coupon": "save10",
                                    "delivery_instructions": "Call on arrival", "discount": 999})
        order = response.get_json()
        self.assertEqual(order["total"], 436)
        self.assertEqual(order["discount"], 44)
        with database_connection() as connection:
            row = connection.execute("SELECT discount, coupon, delivery_instructions FROM orders").fetchone()
            self.assertEqual(tuple(row), (44, "SAVE10", "Call on arrival"))
        self.assertEqual(self.client.post("/place-order", json={**self.order, "coupon": "FAKE"}).status_code, 400)

    def test_address_book_is_private(self):
        self.register()
        self.assertEqual(self.client.post("/delivery-addresses", data={
            "label": "Home", "address": "Park Road", "csrf_token": self.token()}).status_code, 302)
        self.assertIn(b"Park Road", self.client.get("/").data)
        with database_connection() as connection:
            address_id = connection.execute("SELECT id FROM delivery_addresses").fetchone()[0]
        self.client.post("/sign-out", data={"csrf_token": self.token()})
        self.register("other@example.com")
        self.assertNotIn(b"Park Road", self.client.get("/delivery-addresses").data)
        self.client.post(f"/delivery-addresses/{address_id}/remove", data={"csrf_token": self.token()})
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM delivery_addresses").fetchone()[0], 1)

    def test_cancel_and_tracking(self):
        self.register()
        response = self.client.post("/place-order", json=self.order, headers={"X-CSRF-Token": self.token()})
        order_id = response.get_json()["order_id"]
        self.assertEqual(self.client.post(f"/my-orders/{order_id}/cancel").status_code, 400)
        self.assertEqual(self.client.post(f"/my-orders/{order_id}/cancel",
                                          data={"csrf_token": self.token()}).status_code, 302)
        self.assertIn(b"Cancelled", self.client.get(f"/my-orders/{order_id}").data)
        headers = {"X-CSRF-Token": self.token()}
        self.assertEqual(self.client.post("/track-order/status", json={"order_id": order_id, "phone": "1111111111"},
                                          headers=headers).status_code, 404)
        status = self.client.post("/track-order/status", json={"order_id": order_id, "phone": "9876543210"},
                                  headers=headers)
        self.assertEqual(status.get_json()["status"], "Cancelled")


if __name__ == "__main__":
    unittest.main()
