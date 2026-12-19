import tempfile
import unittest
from pathlib import Path
from app import app, database_connection


class SavedRestaurantTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        old = app.config["DATABASE"]
        self.addCleanup(app.config.__setitem__, "DATABASE", old)
        app.config["DATABASE"] = str(Path(directory.name) / "test.sqlite3")
        self.client = app.test_client()

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def register(self, email):
        self.client.get("/register")
        return self.client.post("/register", data={
            "name": "Asha", "email": email, "password": "a long test password",
            "csrf_token": self.token()
        })

    def update(self, name, saved):
        return self.client.post("/saved-restaurants/update",
                                json={"restaurant": name, "saved": saved},
                                headers={"X-CSRF-Token": self.token()})

    def test_sign_in_required(self):
        self.assertEqual(self.client.get("/saved-restaurants").status_code, 302)
        self.assertEqual(self.client.post("/saved-restaurants/update",
                                          json={"restaurant": "Spice Kitchen", "saved": "1"}).status_code, 401)
        self.assertIn(b"Sign in to save", self.client.get("/").data)

    def test_save_remove_and_isolation(self):
        self.assertEqual(self.register("asha@example.com").status_code, 302)
        self.assertTrue(self.update("Spice Kitchen", "1").get_json()["saved"])
        self.assertTrue(self.update("Spice Kitchen", "1").get_json()["saved"])
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM saved_restaurants").fetchone()[0], 1)
        page = self.client.get("/saved-restaurants")
        self.assertIn(b"Spice Kitchen", page.data)
        self.assertNotIn(b"Pizza Corner", page.data)
        self.assertIn(b'aria-pressed="true"', self.client.get("/").data)
        self.client.post("/sign-out", data={"csrf_token": self.token()})
        self.register("other@example.com")
        self.assertNotIn(b"Spice Kitchen", self.client.get("/saved-restaurants").data)
        self.client.post("/sign-out", data={"csrf_token": self.token()})
        self.client.get("/sign-in")
        self.client.post("/sign-in", data={"email": "asha@example.com", "password": "a long test password",
                                           "csrf_token": self.token()})
        self.assertFalse(self.update("Spice Kitchen", "0").get_json()["saved"])
        self.assertIn(b"haven't saved", self.client.get("/saved-restaurants").data)

    def test_validation_and_form_removal(self):
        self.register("asha@example.com")
        self.assertEqual(self.client.post("/saved-restaurants/update",
                                          json={"restaurant": "Spice Kitchen", "saved": "1"}).status_code, 400)
        self.assertEqual(self.update("Unknown", "1").status_code, 400)
        self.assertEqual(self.update("Spice Kitchen", "invalid").status_code, 400)
        self.update("Pizza Corner", "1")
        response = self.client.post("/saved-restaurants/update", data={
            "csrf_token": self.token(), "restaurant": "Pizza Corner", "saved": "0", "return_to": "saved"
        })
        self.assertTrue(response.location.endswith("/saved-restaurants"))
        self.assertIn(b"haven't saved", self.client.get("/saved-restaurants").data)


if __name__ == "__main__":
    unittest.main()
