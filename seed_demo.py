"""Creates (or resets) a demo account so you never have to retype the setup.
Run from the project folder with the venv active:  python3 seed_demo.py
"""
from werkzeug.security import generate_password_hash

from app import create_app
from models import db, LedgerEntry, Rule, User

DEMO_EMAIL = "demo@paysplit.test"
DEMO_PASSWORD = "demo12345"

# money is in kobo: 10_000_000 kobo = ₦100,000
DEMO_RULES = [
    dict(label="Savings (10%)", destination_type="savings", split_type="percent", value=10),
    dict(label="Mother", destination_type="external", split_type="fixed",
         value=10_000_000, bank_code="057", account_number="1000000001"),
    dict(label="Brother", destination_type="external", split_type="fixed",
         value=5_000_000, bank_code="057", account_number="1000000001"),
    dict(label="Emergency fund", destination_type="savings", split_type="fixed", value=20_000_000),
]

app = create_app()
with app.app_context():
    user = User.query.filter_by(email=DEMO_EMAIL).first()
    if user is None:
        user = User(email=DEMO_EMAIL, password_hash=generate_password_hash(DEMO_PASSWORD))
        db.session.add(user)
        db.session.flush()  # gives a brand-new user its id

    # reset the demo account to a known clean state every time
    user.password_hash = generate_password_hash(DEMO_PASSWORD)
    user.monthly_income = 60_000_000  # ₦600,000
    user.pay_day = 25

    LedgerEntry.query.filter_by(user_id=user.id).delete()
    user.rules.clear()
    db.session.flush()
    for rule in DEMO_RULES:
        user.rules.append(Rule(**rule))
    db.session.commit()

    print("Demo account ready.")
    print("  Email:    " + DEMO_EMAIL)
    print("  Password: " + DEMO_PASSWORD)
    print("  Income ₦600,000 with 4 rules, no payments yet.")