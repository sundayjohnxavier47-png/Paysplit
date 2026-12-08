"""Checks that PaySplit is set up correctly and fixes what it safely can.
Run from the project folder with the venv active:  python3 check_setup.py
"""
import importlib
import os
import subprocess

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


print("\n1. Project files (must exist AND not be empty)")
FILES = [
    "app.py", "config.py", "models.py", "auth.py", "dashboard.py",
    "services/__init__.py", "services/money.py", "services/splitting.py",
    "services/payments.py", "services/scheduler.py",
    "templates/base.html", "templates/home.html", "templates/login.html",
    "templates/register.html", "templates/dashboard.html",
    "templates/rule_form.html", "templates/history.html",
]
for path in FILES:
    exists = os.path.exists(path)
    # services/__init__.py is meant to be empty
    filled = exists and (os.path.getsize(path) > 0 or path.endswith("__init__.py"))
    report(filled, path, "create it and paste the full file I gave you")

print("\n1b. Files are the latest version")
MARKERS = [
    ("config.py", "CRON_TOKEN"),
    ("models.py", "BigInteger"),
    ("models.py", "recipient_code"),
    ("app.py", "cron_run_due_splits"),
    ("services/payments.py", "PaymentUnknown"),
    ("services/splitting.py", "def settle"),
    ("services/scheduler.py", "problems"),
    ("dashboard.py", "made, moved, problems"),
]
for path, marker in MARKERS:
    try:
        content = open(path).read()
    except FileNotFoundError:
        content = ""
    report(marker in content, "{} is the latest version".format(path),
           "tell me, and I will send you the complete {}".format(path))

PACKAGES = [
    ("flask", "flask"), ("flask_sqlalchemy", "flask-sqlalchemy"),
    ("apscheduler", "apscheduler"), ("requests", "requests"),
    ("dotenv", "python-dotenv"), ("gunicorn", "gunicorn"),
    ("psycopg2", "psycopg2-binary"),
]

print("\n2. Python packages installed in this venv")
for module, pip_name in PACKAGES:
    try:
        importlib.import_module(module)
        installed = True
    except ImportError:
        installed = False
    report(installed, pip_name, "pip install " + pip_name)

print("\n3. requirements.txt (what the hosting server installs)")
try:
    listed = open("requirements.txt").read().lower().replace("_", "-")
except FileNotFoundError:
    listed = ""
for _, pip_name in PACKAGES:
    report(pip_name in listed, pip_name, "pip freeze > requirements.txt")

print("\n4. Paystack key and Git safety")
key = ""
if os.path.exists(".env"):
    for line in open(".env"):
        if line.strip().startswith("PAYSTACK_SECRET_KEY="):
            key = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
report(os.path.exists(".env"), ".env file exists", "run: touch .env")
report(
    key.startswith("sk_test_") and "your_key_here" not in key,
    "PAYSTACK_SECRET_KEY in .env is a real test key (sk_test_...)",
    "create the Paystack account and paste the Test Secret Key into .env",
)
try:
    ignored = subprocess.run(["git", "check-ignore", "-q", ".env"]).returncode == 0
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", ".env"], capture_output=True
    ).returncode == 0
    report(ignored, ".env is ignored by Git", "add a line containing .env to .gitignore")
    report(not tracked, ".env is NOT committed to Git", "run: git rm --cached .env  (and tell me, the key must be replaced)")
except FileNotFoundError:
    print("  (git not found, skipped the Git checks)")

print("\n5. Database columns added in Step 7")
try:
    from sqlalchemy import inspect, text

    from app import create_app
    from models import db

    app = create_app()
    with app.app_context():
        inspector = inspect(db.engine)
        needed = {
            "rule": [("recipient_code", "VARCHAR(50)")],
            "ledger_entry": [("provider_reference", "VARCHAR(80)"), ("note", "VARCHAR(200)")],
        }
        for table, columns in needed.items():
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, sql_type in columns:
                if name in existing:
                    report(True, "{}.{}".format(table, name))
                else:
                    db.session.execute(text("ALTER TABLE {} ADD COLUMN {} {}".format(table, name, sql_type)))
                    db.session.commit()
                    print("  FIXED    added missing column {}.{}".format(table, name))
except Exception as exc:
    report(False, "the app could not start: {}".format(exc), "fix the problems above first, then run this again")

print()
if problems:
    print("{} problem(s) found. Fix them, then run this script again.".format(problems))
else:
    print("Everything is set up correctly.")