"""Small server-side client for Razorpay Orders and Payments APIs."""
import base64
import hashlib
import hmac
import json
import urllib.error
import urllib.request


class GatewayError(Exception):
    pass


def signature_matches(secret, message, signature):
    if not secret or not isinstance(signature, str):
        return False
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


class RazorpayGateway:
    def __init__(self, key_id, key_secret):
        self.key_id = key_id
        self.key_secret = key_secret

    def request(self, path, payload=None):
        credentials = base64.b64encode(f"{self.key_id}:{self.key_secret}".encode()).decode()
        headers = {"Authorization": "Basic " + credentials, "Content-Type": "application/json"}
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request("https://api.razorpay.com/v1/" + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                return json.load(response)
        except (OSError, ValueError, urllib.error.URLError) as error:
            raise GatewayError("Payment service is unavailable. Please try again.") from error

    def create_order(self, amount, receipt):
        return self.request("orders", {"amount": amount, "currency": "INR", "receipt": receipt})

    def payment(self, payment_id):
        return self.request("payments/" + payment_id)
