import tempfile
import unittest
from pathlib import Path
from app import app, database_connection


class AdminSearchTests(unittest.TestCase):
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
        with database_connection() as connection:
            for i in range(25):
                connection.execute(
                    """INSERT INTO orders (order_id, customer_name, phone, address, subtotal, delivery_fee, total, status)
                       VALUES (?, ?, ?, 'Park Road', 220, 40, 260, ?)""",
                    (f"REF{i:03}", "Asha Rao" if i == 0 else f"Customer {i}", "+91 98765 43210",
                     "Delivered" if i == 0 else "Pending"),
                )

    def test_search_and_status(self):
        page = self.client.get("/admin?q=asha&status=Delivered")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"REF000", page.data)
        self.assertNotIn(b"REF001", page.data)
        phone = self.client.get("/admin?q=9876543210&status=Delivered")
        self.assertEqual(phone.status_code, 200)
        self.assertIn(b"REF000", phone.data)
        self.assertEqual(self.client.get("/admin?q=asha&status=Pending").status_code, 200)
        self.assertEqual(self.client.get("/admin?status=Invalid").status_code, 400)

    def test_pagination_and_filter_preserved_after_update(self):
        page = self.client.get("/admin?page=2")
        self.assertIn(b"Page 2 of 2", page.data)
        self.assertIn(b"REF000", page.data)
        with self.client.session_transaction() as session:
            token = session["csrf_token"]
        response = self.client.post("/admin/orders/REF000/status", data={
            "status": "Delivered", "csrf_token": token, "q": "Asha", "filter_status": "Delivered", "page": "1",
        })
        self.assertIn("q=Asha", response.headers["Location"])
        self.assertIn("status=Delivered", response.headers["Location"])

    def test_invalid_page_and_auth(self):
        self.assertEqual(self.client.get("/admin?page=0").status_code, 400)
        self.assertEqual(self.client.get("/admin?page=bad").status_code, 400)
        self.assertEqual(app.test_client().get("/admin?q=Asha").status_code, 302)


if __name__ == "__main__":
    unittest.main()
