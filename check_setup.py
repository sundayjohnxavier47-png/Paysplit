"""Check that PaySplit is set up locally.

Usage:  python check_setup.py

It reports missing files, packages and environment variable NAMES. It never
prints or reads out a secret value.
"""

import importlib
import os
import subprocess

import config  # noqa: F401  (importing config loads the .env file)

problems = 0


def report(ok, message, fix=""):
    global problems
    if ok:
        print("  OK       " + message)
    else:
        problems += 1
        print("  MISSING  " + message)
        if fix:
            print("           fix: " + fix)


print("\n1. Project files")
FILES = [
    "app.py", "config.py", "models.py", "auth.py", "dashboard.py", "setup.py",
    "kyc.py", "webhooks.py",
    "services/__init__.py", "services/money.py", "services/ledger.py",
    "services/ports.py", "services/status.py", "services/allocation.py",
    "services/execution.py", "services/splitting.py", "services/scheduler.py",
    "services/webhooks.py", "services/reconciliation.py", "services/mailer.py",
    "services/tokens.py", "services/rate_limit.py", "services/audit.py",
    "services/notifications.py",
    "services/providers/hepaid.py", "services/providers/dojah.py",
    "templates/base.html", "templates/home.html", "templates/login.html",
    "templates/register.html", "templates/dashboard.html",
    "templates/wallets.html", "templates/wallet_form.html",
    "templates/beneficiaries.html", "templates/rule_form.html",
    "templates/history.html", "templates/kyc.html",
    "templates/collection_account.html", "templates/verify_notice.html",
    "templates/verify_result.html", "templates/forgot_password.html",
    "templates/reset_password.html", "templates/notifications.html",
    "templates/transaction_detail.html", "templates/receipt.html",
    "templates/settings.html",
    "reset_db.py",
]
for path in FILES:
    exists = os.path.exists(path)
    filled = exists and (os.path.getsize(path) > 0 or path.endswith("__init__.py"))
    report(filled, path, "create the file or restore it from Git")

print("\n2. Python packages")
PACKAGES = [
    ("flask", "flask"), ("flask_sqlalchemy", "flask-sqlalchemy"),
    ("flask_wtf", "flask-wtf"), ("apscheduler", "apscheduler"),
    ("requests", "requests"), ("dotenv", "python-dotenv"),
    ("gunicorn", "gunicorn"), ("psycopg2", "psycopg2-binary"),
]
for module, pip_name in PACKAGES:
    try:
        importlib.import_module(module)
        installed = True
    except ImportError:
        installed = False
    report(installed, pip_name, "pip install " + pip_name)

print("\n3. requirements.txt")
try:
    listed = open("requirements.txt").read().lower().replace("_", "-")
except FileNotFoundError:
    listed = ""
for _, pip_name in PACKAGES:
    report(pip_name in listed, pip_name, "pip freeze > requirements.txt")

print("\n4. Environment variable NAMES (values are never printed)")
REQUIRED = [
    "SECRET_KEY",
    "HEPAID_SECRET_KEY",
    "HEPAID_BASE_URL",
    "HEPAID_WEBHOOK_SECRET",
    "CRON_TOKEN",
    "DOJAH_APP_ID",
    "DOJAH_PRIVATE_KEY",
    "SMTP_FROM",
]
for name in REQUIRED:
    value = os.environ.get(name, "")
    report(bool(value), name, "add {} to .env (or the host's environment)".format(name))

# Either transport works: Brevo, ZeptoMail's HTTPS API, or SMTP.
email_configured = bool(
    os.environ.get("BREVO_API_KEY")
    or os.environ.get("ZEPTOMAIL_API_TOKEN")
    or os.environ.get("SMTP_PASSWORD")
)
report(
    email_configured,
    "email credential (BREVO_API_KEY / ZEPTOMAIL_API_TOKEN / SMTP_PASSWORD)",
    "add BREVO_API_KEY (preferred) or another email credential to .env",
)

print("\n5. Git safety")
try:
    ignored = subprocess.run(["git", "check-ignore", "-q", ".env"]).returncode == 0
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", ".env"], capture_output=True
    ).returncode == 0
    report(ignored, ".env is ignored by Git", "add .env to .gitignore")
    report(not tracked, ".env is NOT committed to Git", "run: git rm --cached .env")
except FileNotFoundError:
    print("  (git not found, skipped the Git checks)")

print("\n6. Database can be opened")
try:
    from app import create_app
    from models import db

    app = create_app()
    with app.app_context():
        db.create_all()
        report(True, "tables created/verified ({} tables)".format(len(db.metadata.tables)))
except Exception as exc:
    report(False, "the app could not start: {}".format(exc), "fix the problems above first")

print()
if problems:
    print("{} problem(s) found. Fix them, then run this script again.".format(problems))
else:
    print("Everything is set up correctly.")
