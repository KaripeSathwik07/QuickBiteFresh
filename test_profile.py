import tempfile
import unittest
from pathlib import Path
from app import app


class ProfileTests(unittest.TestCase):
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

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def test_save_prefills_checkout_and_clear(self):
        response = self.client.post("/profile", data={
            "phone": "+91 98765 43210", "address": "12 Park Road", "csrf_token": self.token(),
        })
        self.assertEqual(response.status_code, 302)
        home = self.client.get("/")
        self.assertIn(b"+91 98765 43210", home.data)
        self.assertIn(b"12 Park Road", home.data)
        self.assertEqual(home.headers["Cache-Control"], "no-store")
        self.client.post("/profile", data={"phone": "", "address": "", "csrf_token": self.token()})
        self.assertNotIn(b"12 Park Road", self.client.get("/").data)

    def test_authentication_validation_and_csrf(self):
        self.assertEqual(app.test_client().get("/profile").status_code, 302)
        self.assertEqual(self.client.post("/profile", data={"phone": "123"}).status_code, 400)
        page = self.client.post("/profile", data={"phone": "123", "address": "abc", "csrf_token": self.token()})
        self.assertIn(b"valid phone", page.data)
        page = self.client.post("/profile", data={"phone": "", "address": "abc", "csrf_token": self.token()})
        self.assertIn(b"5 and 500", page.data)


if __name__ == "__main__":
    unittest.main()
