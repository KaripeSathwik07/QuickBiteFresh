# QuickBiteFresh

A responsive food-delivery web application built with Flask and SQLite. Customers can discover restaurants, manage a cart and place orders. Restaurant partners and administrators have dedicated workflows.

![QuickBiteFresh discovery page](docs/screenshots/discovery.png)

## Features

- Restaurant discovery with search, cuisine filters, sorting and saved favourites
- Menu availability, vegetarian filters, cart quantities and coupon codes
- Checkout with saved addresses, delivery instructions and scheduled delivery
- Customer accounts, order history, reordering, reviews and cancellation of eligible orders
- Order tracking with optional, consent-based courier location sharing
- Restaurant partner applications, admin approval and partner menu management
- Admin dashboard for orders, menu prices, availability and sales reports
- Razorpay checkout, server-side payment verification and signed webhooks

## Technology

Python, Flask, SQLite, HTML, CSS and JavaScript. Razorpay is optional for online payments.

## Run locally

Use Python 3.11 or newer.

```bash
git clone YOUR_REPOSITORY_URL
cd QuickBiteFresh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

On Windows, activate the environment with `.venv\Scripts\activate`. Open [http://localhost:5001](http://localhost:5001). The database is created automatically in `instance/`.

To enable the admin dashboard, set a password before starting the app.

```bash
export QUICKBITE_ADMIN_PASSWORD="choose-a-strong-password"
```

On Windows PowerShell, use `$env:QUICKBITE_ADMIN_PASSWORD="choose-a-strong-password"`. Admin sign-in is available in the home page footer.

## Integrations

See [Integration setup](INTEGRATIONS.md) for Razorpay credentials, webhooks, HTTPS and courier sharing. Online payments are hidden until credentials are configured. Courier GPS requires browser permission and a secure context. Live payments and phone GPS require external testing.

## Tests

```bash
python -m unittest discover -q
```

The automated suite uses temporary databases and mocks the payment gateway. It does not charge cards or access real GPS devices.

## Project layout

```text
app.py                    Flask routes, database and business logic
razorpay_gateway.py       Server-side Razorpay API client
templates/                HTML pages
static/                   Styles, scripts and images
test_*.py                 Automated tests
docs/                     Portfolio materials
```

## Security and deployment

This is a portfolio and local-development project. Before public deployment, configure a stable session secret, HTTPS and secure cookies, a production server, rate limiting, backups and privacy controls. Keep API keys and the SQLite database private. Review partner applications manually and test payment reconciliation and refunds before accepting real orders.

Food photo credits and license information are in [static/images/CREDITS.md](static/images/CREDITS.md).
