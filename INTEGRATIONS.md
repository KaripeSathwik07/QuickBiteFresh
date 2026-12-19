# QuickBiteFresh integrations

## Razorpay

Create a Razorpay account and start with test mode. Set these environment variables in the terminal that starts Flask.

```bash
export RAZORPAY_KEY_ID="your_test_key_id"
export RAZORPAY_KEY_SECRET="your_test_key_secret"
export RAZORPAY_WEBHOOK_SECRET="a_separate_webhook_secret"
export QUICKBITE_SECRET_KEY="a_long_random_session_secret"
# Enable only when serving the app over HTTPS
# export QUICKBITE_HTTPS=1
.venv/bin/python app.py
```

Keep secrets out of source files and screenshots. Online payment appears at checkout once the key ID and secret are configured. Enable automatic capture in the Razorpay dashboard. Configure a webhook for `payment.captured` at `https://YOUR_PUBLIC_HOST/payments/razorpay-webhook` using the same webhook secret. A public HTTPS deployment is needed for webhooks. Test using Razorpay test mode before switching to live keys. Payments that need a refund must be handled in Razorpay and reconciled by an administrator. Orders marked for review require manual attention.

Official guide: https://razorpay.com/docs/payments/orders/
Webhook guide: https://razorpay.com/docs/webhooks/

## Courier location

Use a trusted HTTPS deployment reachable from the courier's phone. In the admin dashboard, move an order to Preparing or Out for delivery and create a courier sharing link. Share it privately with the assigned courier. The courier opens it, grants location permission, and presses Start sharing. Customers use their order reference and phone number on Track order. Location appears while the order is Out for delivery and expires after two minutes without an update. The courier can stop sharing and the admin can revoke the link. Sharing needs the courier page open and location permission. Links expire after 12 hours.

## Restaurant partners

A partner creates a QuickBite account and opens Restaurant partner portal from the home page. They submit their restaurant and menu. An admin reviews the application under Partner applications. Approved restaurants appear in discovery and can manage their own item prices and availability. Their portal shows their recent order items. The admin manages overall order status.

This is a local development app. Before public use, configure a stable session secret, HTTPS, secure cookies, a production server, backups, access controls, rate limits and appropriate privacy policies. Verify partner identity and business requirements during manual approval.
