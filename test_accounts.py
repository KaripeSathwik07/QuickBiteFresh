import tempfile
import unittest
from pathlib import Path
from app import app, database_connection


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        old = app.config["DATABASE"]
        self.addCleanup(app.config.__setitem__, "DATABASE", old)
        app.config["DATABASE"] = str(Path(self.tempdir.name) / "test.sqlite3")
        self.client = app.test_client()
        self.password = "a long test password"

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def register(self, email="asha@example.com"):
        self.client.get("/register")
        return self.client.post("/register", data={
            "name": "Asha", "email": email, "password": self.password, "csrf_token": self.token(),
        })

    def test_register_hash_and_logout_login(self):
        self.assertEqual(self.register().status_code, 302)
        with database_connection() as connection:
            stored = connection.execute("SELECT password_hash FROM customers").fetchone()[0]
            self.assertNotEqual(stored, self.password)
        self.assertEqual(self.client.get("/my-orders").status_code, 200)
        self.client.post("/sign-out", data={"csrf_token": self.token()})
        self.assertEqual(self.client.get("/my-orders").status_code, 302)
        self.client.get("/sign-in")
        self.client.post("/sign-in", data={"email": "asha@example.com", "password": "wrong", "csrf_token": self.token()})
        self.assertEqual(self.client.get("/my-orders").status_code, 302)
        response = self.client.post("/sign-in", data={
            "email": "ASHA@example.com", "password": self.password, "csrf_token": self.token(),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/my-orders").status_code, 200)

    def test_orders_private_and_csrf_protected(self):
        self.register()
        order = {"name": "Asha", "phone": "9876543210", "address": "Park Road",
                 "items": [{"name": "Chicken Biryani", "quantity": 1}]}
        self.assertEqual(self.client.post("/place-order", json=order).status_code, 400)
        response = self.client.post("/place-order", json=order, headers={"X-CSRF-Token": self.token()})
        self.assertEqual(response.status_code, 200)
        reference = response.get_json()["order_id"].encode()
        self.assertIn(reference, self.client.get("/my-orders").data)
        self.client.post("/sign-out", data={"csrf_token": self.token()})
        self.register("other@example.com")
        self.assertNotIn(reference, self.client.get("/my-orders").data)

    def test_validation_and_csrf(self):
        self.assertEqual(self.client.post("/register", data={}).status_code, 400)
        self.client.get("/register")
        response = self.client.post("/register", data={
            "name": "Asha", "email": "asha@example.com", "password": "short", "csrf_token": self.token(),
        })
        self.assertIn(b"12 and 128", response.data)


if __name__ == "__main__":
    unittest.main()
