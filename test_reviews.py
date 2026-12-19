import tempfile
import unittest
from pathlib import Path
from app import app, database_connection


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        old = app.config["DATABASE"]
        self.addCleanup(app.config.__setitem__, "DATABASE", old)
        app.config["DATABASE"] = str(Path(self.tempdir.name) / "test.sqlite3")
        self.client = app.test_client()
        self.register("asha@example.com")
        response = self.client.post("/place-order", json={
            "name": "Asha", "phone": "9876543210", "address": "Park Road",
            "items": [{"name": "Chicken Biryani", "quantity": 1}],
        }, headers={"X-CSRF-Token": self.token()})
        self.order_id = response.get_json()["order_id"]
        self.url = f"/my-orders/{self.order_id}/review"

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def register(self, email):
        self.client.get("/register")
        self.client.post("/register", data={
            "name": "Customer", "email": email, "password": "a long test password",
            "csrf_token": self.token(),
        })

    def deliver(self):
        with database_connection() as connection:
            connection.execute("UPDATE orders SET status = 'Delivered' WHERE order_id = ?", (self.order_id,))

    def test_only_delivered_and_one_review(self):
        data = {"rating": "5", "comment": "Excellent", "csrf_token": self.token()}
        self.assertEqual(self.client.post(self.url, data=data).status_code, 400)
        self.deliver()
        self.assertEqual(self.client.post(self.url, data=data).status_code, 302)
        self.client.post(self.url, data={**data, "rating": "1"})
        page = self.client.get(f"/my-orders/{self.order_id}")
        self.assertIn(b"Excellent", page.data)
        self.assertIn(b"5 / 5", page.data)
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM order_reviews").fetchone()[0], 1)
        old_password = app.config["ADMIN_PASSWORD"]
        self.addCleanup(app.config.__setitem__, "ADMIN_PASSWORD", old_password)
        app.config["ADMIN_PASSWORD"] = "test-password"
        with self.client.session_transaction() as session:
            session["admin"] = True
        self.assertIn(b"Excellent", self.client.get("/admin").data)

    def test_owner_csrf_and_validation(self):
        self.deliver()
        self.assertEqual(self.client.post(self.url, data={"rating": "5"}).status_code, 400)
        self.client.post(self.url, data={"rating": "9", "csrf_token": self.token()})
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM order_reviews").fetchone()[0], 0)
        self.client.post("/sign-out", data={"csrf_token": self.token()})
        self.register("other@example.com")
        self.assertEqual(self.client.post(self.url, data={"rating": "5", "csrf_token": self.token()}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
