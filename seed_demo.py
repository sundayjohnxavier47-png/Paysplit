"""Create a demo account with savings wallets and rules.

Run after `python reset_db.py --yes`:
    python seed_demo.py

The demo has no collection account or KYC yet; those need the real provider
sandboxes. It is useful for looking at the setup screens and the dashboard.
"""

from models import Rule, User, Wallet, db, utcnow
from werkzeug.security import generate_password_hash

from app import create_app

DEMO_EMAIL = "demo@paysplit.test"
DEMO_PASSWORD = "demo12345"


def main():
    app = create_app()
    with app.app_context():
        if User.query.filter_by(email=DEMO_EMAIL).first():
            print("Demo account already exists: " + DEMO_EMAIL)
            return

        user = User(
            email=DEMO_EMAIL,
            full_name="Demo User",
            password_hash=generate_password_hash(DEMO_PASSWORD),
            expected_income=60_000_000,  # ₦600,000 in kobo
            pay_day=25,
            # A local demo account skips the email inbox; real accounts cannot.
            email_verified_at=utcnow(),
        )
        db.session.add(user)
        db.session.flush()

        rent = Wallet(user_id=user.id, name="Rent", target_amount=24_000_000)  # ₦240,000
        emergency = Wallet(user_id=user.id, name="Emergency fund")
        db.session.add_all([rent, emergency])
        db.session.flush()

        db.session.add_all(
            [
                Rule(
                    user_id=user.id,
                    wallet_id=rent.id,
                    split_type="percent",
                    value=10,
                    priority=10,
                ),
                Rule(
                    user_id=user.id,
                    wallet_id=emergency.id,
                    split_type="fixed",
                    value=5_000_000,  # ₦50,000
                    priority=20,
                ),
            ]
        )
        db.session.commit()

        print("Demo account ready.")
        print("  Email:    " + DEMO_EMAIL)
        print("  Password: " + DEMO_PASSWORD)
        print("  Expected income NGN 600,000 with 2 savings rules.")


if __name__ == "__main__":
    main()
