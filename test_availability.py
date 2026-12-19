import tempfile
import unittest
from pathlib import Path
from app import app


class AvailabilityTests(unittest.TestCase):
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
                      "items": [{"name": "Chicken Biryani", "quantity": 1}]}

    def token(self, client):
        with client.session_transaction() as session:
            return session["csrf_token"]

    def set_available(self, value):
        return self.admin.post("/admin/menu", data={"name": "Chicken Biryani", "available": value,
                                                    "csrf_token": self.token(self.admin)})

    def test_sold_out_blocks_checkout_and_can_be_restored(self):
        self.assertEqual(self.set_available("0").status_code, 302)
        self.assertIn(b'"available": false', self.customer.get("/").data)
        self.assertEqual(self.customer.post("/place-order", json=self.order).status_code, 409)
        self.assertEqual(self.set_available("1").status_code, 302)
        self.assertEqual(self.customer.post("/place-order", json=self.order).status_code, 200)

    def test_admin_auth_csrf_and_validation(self):
        self.assertEqual(self.customer.get("/admin/menu").status_code, 302)
        self.assertEqual(self.admin.post("/admin/menu", data={"name": "Chicken Biryani", "available": "0"}).status_code, 400)
        self.assertEqual(self.admin.post("/admin/menu", data={"name": "Unknown", "available": "0",
                         "csrf_token": self.token(self.admin)}).status_code, 400)
        self.assertEqual(self.admin.get("/admin/menu").status_code, 200)

    def test_reorder_excludes_sold_out(self):
        self.customer.get("/register")
        self.customer.post("/register", data={"name": "Asha", "email": "asha@example.com",
            "password": "a long test password", "csrf_token": self.token(self.customer)})
        token = self.token(self.customer)
        order_id = self.customer.post("/place-order", json=self.order,
            headers={"X-CSRF-Token": token}).get_json()["order_id"]
        self.set_available("0")
        response = self.customer.post(f"/my-orders/{order_id}/reorder", data={"csrf_token": token})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
