import tempfile
import unittest
from pathlib import Path
from app import app, database_connection, PRICES


class ReorderTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        old = app.config["DATABASE"]
        self.addCleanup(app.config.__setitem__, "DATABASE", old)
        app.config["DATABASE"] = str(Path(self.tempdir.name) / "test.sqlite3")
        self.client = app.test_client()
        self.client.get("/register")
        self.client.post("/register", data={
            "name": "Asha", "email": "asha@example.com", "password": "a long test password",
            "csrf_token": self.token(),
        })
        response = self.client.post("/place-order", json={
            "name": "Asha", "phone": "9876543210", "address": "Park Road",
            "items": [{"name": "Chicken Biryani", "quantity": 2}],
        }, headers={"X-CSRF-Token": self.token()})
        self.order_id = response.get_json()["order_id"]

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def test_current_prices_and_csrf(self):
        url = f"/my-orders/{self.order_id}/reorder"
        self.assertEqual(self.client.post(url).status_code, 400)
        old_price = PRICES["Chicken Biryani"]
        try:
            PRICES["Chicken Biryani"] = 250
            result = self.client.post(url, data={"csrf_token": self.token()}).get_json()
            self.assertEqual(result["items"], [{"name": "Chicken Biryani", "quantity": 2, "price": 250}])
        finally:
            PRICES["Chicken Biryani"] = old_price

    def test_other_customer_cannot_reorder(self):
        self.client.post("/sign-out", data={"csrf_token": self.token()})
        self.client.get("/register")
        self.client.post("/register", data={
            "name": "Other", "email": "other@example.com", "password": "another long password",
            "csrf_token": self.token(),
        })
        response = self.client.post(f"/my-orders/{self.order_id}/reorder", data={"csrf_token": self.token()})
        self.assertEqual(response.status_code, 404)

    def test_unavailable_items(self):
        with database_connection() as connection:
            connection.execute("UPDATE order_items SET name = 'Retired item' WHERE order_id = ?", (self.order_id,))
        response = self.client.post(f"/my-orders/{self.order_id}/reorder", data={"csrf_token": self.token()})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.application.test_client().post(
            f"/my-orders/{self.order_id}/reorder").status_code, 401)


if __name__ == "__main__":
    unittest.main()
