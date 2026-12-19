import tempfile
import unittest
from pathlib import Path
from app import app


class OrderDetailsTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        old = app.config["DATABASE"]
        self.addCleanup(app.config.__setitem__, "DATABASE", old)
        app.config["DATABASE"] = str(Path(self.tempdir.name) / "test.sqlite3")
        self.client = app.test_client()
        self.register("asha@example.com")
        response = self.client.post("/place-order", json={
            "name": "Asha", "phone": "9876543210", "address": "12 Park Road",
            "items": [{"name": "Chicken Biryani", "quantity": 2}],
        }, headers={"X-CSRF-Token": self.token()})
        self.order_id = response.get_json()["order_id"]
        self.url = f"/my-orders/{self.order_id}"

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def register(self, email):
        self.client.get("/register")
        self.client.post("/register", data={
            "name": "Customer", "email": email, "password": "a long test password",
            "csrf_token": self.token(),
        })

    def test_details_show_order_snapshot(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        for value in (b"Chicken Biryani", b"12 Park Road", b"9876543210", b"480"):
            self.assertIn(value, response.data)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn(b"View order details", self.client.get("/my-orders").data)

    def test_private_to_owner(self):
        self.assertEqual(app.test_client().get(self.url).status_code, 302)
        self.client.post("/sign-out", data={"csrf_token": self.token()})
        self.register("other@example.com")
        self.assertEqual(self.client.get(self.url).status_code, 404)


if __name__ == "__main__":
    unittest.main()
