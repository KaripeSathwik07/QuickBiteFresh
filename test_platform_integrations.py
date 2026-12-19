import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import app, database_connection


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        keys = ("DATABASE", "ADMIN_PASSWORD", "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET")
        old = {key: app.config[key] for key in keys}
        self.addCleanup(app.config.update, old)
        app.config.update(DATABASE=str(Path(directory.name) / "test.sqlite3"), ADMIN_PASSWORD="admin-test",
                          RAZORPAY_KEY_ID="rzp_test_example", RAZORPAY_KEY_SECRET="secret",
                          RAZORPAY_WEBHOOK_SECRET="webhook-secret")
        self.client = app.test_client()
        self.client.get("/")
        self.order = {"name": "Asha", "phone": "9876543210", "address": "Park Road",
                      "items": [{"name": "Chicken Biryani", "quantity": 2}]}

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def admin(self):
        self.client.get("/admin/login")
        self.client.post("/admin/login", data={"password": "admin-test", "csrf_token": self.token()})

    def register(self):
        self.client.get("/register")
        return self.client.post("/register", data={"name": "Partner", "email": "partner@example.com",
            "password": "a long test password", "csrf_token": self.token()})

    @patch("app.payment_gateway")
    def test_online_payment_requires_verified_capture(self, gateway):
        gateway.return_value.create_order.return_value = {"id": "order_ABC123"}
        gateway.return_value.payment.return_value = {"id": "pay_ABC123", "order_id": "order_ABC123",
            "status": "captured", "amount": 48000, "currency": "INR"}
        response = self.client.post("/place-order", json={**self.order, "payment_method": "online"})
        self.assertEqual(response.status_code, 200)
        order = response.get_json()
        self.assertEqual(order["checkout"]["amount"], 48000)
        headers = {"X-CSRF-Token": self.token()}
        signature = hmac.new(b"secret", b"order_ABC123|pay_ABC123", hashlib.sha256).hexdigest()
        data = {"order_id": order["order_id"], "payment_id": "pay_ABC123", "signature": "bad"}
        self.assertEqual(self.client.post("/payments/verify", json=data, headers=headers).status_code, 400)
        data["signature"] = signature
        self.assertEqual(self.client.post("/payments/verify", json=data, headers=headers).get_json()["status"], "paid")
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT payment_status FROM orders").fetchone()[0], "paid")

    @patch("app.payment_gateway")
    def test_webhook_checks_signature_and_amount(self, gateway):
        gateway.return_value.create_order.return_value = {"id": "order_WEB123"}
        self.client.post("/place-order", json={**self.order, "payment_method": "online"})
        entity = {"id": "pay_WEB123", "order_id": "order_WEB123", "status": "captured",
                  "amount": 48000, "currency": "INR"}
        raw = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": entity}}}).encode()
        self.assertEqual(self.client.post("/payments/razorpay-webhook", data=raw).status_code, 400)
        signature = hmac.new(b"webhook-secret", raw, hashlib.sha256).hexdigest()
        for _ in range(2):
            self.assertEqual(self.client.post("/payments/razorpay-webhook", data=raw, content_type="application/json",
                headers={"X-Razorpay-Signature": signature}).status_code, 200)

    def test_partner_approval_and_menu_ownership(self):
        self.register()
        response = self.client.post("/partners", data={"name": "Garden Kitchen", "cuisine": "Healthy",
            "address": "12 Park Road", "menu": "Garden Wrap | 175 | veg | Fresh wrap", "csrf_token": self.token()})
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(b"Garden Kitchen", self.client.get("/").data)
        self.admin()
        with database_connection() as connection:
            application_id = connection.execute("SELECT id FROM partner_applications").fetchone()[0]
        self.client.post(f"/admin/partners/{application_id}", data={"action": "approve", "csrf_token": self.token()})
        self.assertIn(b"Garden Kitchen", self.client.get("/").data)
        self.assertEqual(self.client.post("/partners/menu", data={"name": "Garden Wrap", "price": "190",
            "available": "1", "csrf_token": self.token()}).status_code, 302)
        order = self.client.post("/place-order", json={**self.order, "items": [{"name": "Garden Wrap", "quantity": 1}]},
                                 headers={"X-CSRF-Token": self.token()})
        self.assertEqual(order.get_json()["subtotal"], 190)

    def test_courier_sharing_is_scoped_and_revocable(self):
        order_id = self.client.post("/place-order", json=self.order).get_json()["order_id"]
        self.admin()
        self.client.post(f"/admin/orders/{order_id}/status", data={"status": "Out for delivery", "csrf_token": self.token()})
        response = self.client.post(f"/admin/orders/{order_id}/courier-share", data={"csrf_token": self.token()})
        with database_connection() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM courier_shares").fetchone()[0], 1)
        import re
        token = re.search(rb"/courier#([A-Za-z0-9_-]{43})", response.data).group(1).decode()
        headers = {"X-Courier-Token": token}
        self.assertEqual(self.client.post("/courier/location", json={"latitude": 17.4, "longitude": 78.5,
            "accuracy": 15}, headers=headers).status_code, 200)
        status = self.client.post("/track-order/status", json={"order_id": order_id, "phone": "9876543210"},
                                  headers={"X-CSRF-Token": self.token()})
        self.assertEqual(status.get_json()["location"]["latitude"], 17.4)
        self.client.post(f"/admin/orders/{order_id}/courier-revoke", data={"csrf_token": self.token()})
        self.assertEqual(self.client.post("/courier/location", json={"stop": True}, headers=headers).status_code, 403)


if __name__ == "__main__":
    unittest.main()
