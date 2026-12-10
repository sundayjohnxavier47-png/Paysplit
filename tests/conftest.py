import os

# these must be set BEFORE the app is imported, so tests use a throwaway in-memory database,
# a fake Paystack key and no background timer (environment variables beat the real .env file)
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SCHEDULER_ENABLED"] = "0"
os.environ["PAYSTACK_SECRET_KEY"] = "sk_test_fake"
os.environ["PAYMENT_MODE"] = "paystack"  # tests choose their own mode, whatever is in .env
os.environ["SECRET_KEY"] = "test-secret"
os.environ["CRON_TOKEN"] = "test-cron-token"

import pytest

from app import create_app
from models import db, User, Rule


# a fresh app and empty database for every single test
@pytest.fixture
def app():
    app = create_app()
    app.config["TESTING"] = True
    # most tests post forms without a token; the security tests switch this back on
    app.config["WTF_CSRF_ENABLED"] = False
    with app.app_context():
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


# builds a saved user with rules; each rule is a dict of Rule columns
@pytest.fixture
def make_user(app):
    def _make(rules, income=60_000_000, pay_day=1, email="t@t.com"):
        user = User(email=email, password_hash="x", monthly_income=income, pay_day=pay_day)
        for rule in rules:
            user.rules.append(Rule(**rule))
        db.session.add(user)
        db.session.commit()
        return user

    return _make