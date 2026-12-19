# Render portfolio demo

Connect the GitHub repository to Render and create a Blueprint using render.yaml. The configuration selects a free web service and generates a session secret. The service receives an HTTPS address.

The free service can sleep after inactivity. Its local SQLite database is temporary and can be lost on restart, spin-down or redeploy. Use sample data only. Do not accept real orders or payments on this demo.

Admin sign-in is disabled until QUICKBITE_ADMIN_PASSWORD is configured in Render's environment settings. Razorpay is disabled until its credentials are configured. Keep all secrets in the hosting dashboard. For a real service, use persistent storage or migrate to a managed database, add production security controls and test integrations before launch.

See https://render.com/docs/free and https://render.com/docs/deploy-flask.
