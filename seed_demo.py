"""Create a demo account with savings wallets and rules.

Run after `python reset_db.py --yes`:
    python seed_demo.py

The demo has no collection account or KYC yet; those need the real provider
sandboxes. It is useful for looking at the setup screens and the dashboard.
"""

from models import (
    CollectionAccount,
    KycRecord,
    PayIn,
    Rule,
    User,
    Wallet,
    db,
    utcnow,
)
from services import ledger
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

        # Demo-only KYC and collection account, so the walkthrough works without
        # provider credentials. Both are prefixed demo_ and labelled DEMO in the UI.
        db.session.add(
            KycRecord(
                user_id=user.id,
                id_type="bvn",
                id_last4="2222",
                status="approved",
                liveness_status="approved",
                provider_reference="demo_seed_kyc",
            )
        )
        db.session.add(
            CollectionAccount(
                user_id=user.id,
                provider_reference="demo_seed_va_{}".format(user.id),
                provider_account_id="demo_seed_va",
                status="active",
                account_name="Demo User",
                bank_name="PaySplit Demo Bank",
                bank_code="000",
                account_number="9000000001",
            )
        )
        db.session.flush()

        # One simulated salary so the split can be demonstrated immediately.
        pay_in = PayIn(
            user_id=user.id,
            provider_reference="demo_seed_payin",
            amount=60_000_000,
            sender_name="DEMO EMPLOYER",
            paid_at=utcnow(),
        )
        db.session.add(pay_in)
        db.session.commit()
        ledger.record_pay_in(user.id, "demo_seed_payin", 60_000_000, "DEMO salary pay-in")
        db.session.commit()

        print("Demo account ready.")
        print("  Email:    " + DEMO_EMAIL)
        print("  Password: " + DEMO_PASSWORD)
        print("  DEMO KYC + DEMO collection account + ₦600,000 simulated salary.")
        print("  Wallets and rules: Rent (10%), Emergency fund (₦50,000).")


if __name__ == "__main__":
    main()
