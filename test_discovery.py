import tempfile
import unittest
from pathlib import Path
from app import app


class DiscoveryPageTests(unittest.TestCase):
    def test_landing_page_and_local_photos(self):
        with tempfile.TemporaryDirectory() as directory:
            old = app.config["DATABASE"]
            try:
                app.config["DATABASE"] = str(Path(directory) / "test.sqlite3")
                client = app.test_client()
                page = client.get("/")
                self.assertEqual(page.status_code, 200)
                for text in (b"Explore by cuisine", b"Restaurants near you", b"restaurantSearchForm",
                             b"Spice Kitchen", b"Pizza Corner", b"Burger House"):
                    self.assertIn(text, page.data)
                for image in ("hero.jpg", "biryani.jpg", "pizza.jpg", "burger.jpg"):
                    with client.get("/static/images/" + image) as response:
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.mimetype, "image/jpeg")
            finally:
                app.config["DATABASE"] = old


if __name__ == "__main__":
    unittest.main()
