import pytest
from sqlalchemy.exc import IntegrityError

from models import Disbursement, Rule, SplitRun, User, WebhookEvent, db


def commit_fails():
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_a_rule_needs_exactly_one_destination(make_user, make_wallet, make_beneficiary):
    user = make_user()
    wallet = make_wallet(user)
    beneficiary = make_beneficiary(user)

    db.session.add(
        Rule(
            user_id=user.id, wallet_id=wallet.id, beneficiary_id=beneficiary.id,
            split_type="fixed", value=1000,
        )
    )
    commit_fails()

    db.session.add(Rule(user_id=user.id, split_type="fixed", value=1000))
    commit_fails()


def test_one_rule_per_wallet(make_user, make_wallet):
    user = make_user()
    wallet = make_wallet(user)

    db.session.add(Rule(user_id=user.id, wallet_id=wallet.id, split_type="fixed", value=1000))
    db.session.commit()

    db.session.add(Rule(user_id=user.id, wallet_id=wallet.id, split_type="percent", value=5))
    commit_fails()


def test_one_rule_per_beneficiary(make_user, make_beneficiary):
    user = make_user()
    beneficiary = make_beneficiary(user)

    db.session.add(
        Rule(
            user_id=user.id, beneficiary_id=beneficiary.id,
            split_type="fixed", value=1000,
        )
    )
    db.session.commit()

    db.session.add(
        Rule(
            user_id=user.id, beneficiary_id=beneficiary.id,
            split_type="percent", value=5,
        )
    )
    commit_fails()


def test_one_split_run_per_cycle(make_user):
    user = make_user()
    db.session.add(SplitRun(user_id=user.id, cycle="2026-12", trigger="manual"))
    db.session.commit()

    db.session.add(SplitRun(user_id=user.id, cycle="2026-12", trigger="payin"))
    commit_fails()


def test_one_payment_per_rule_per_cycle(make_user, make_wallet):
    user = make_user()
    wallet = make_wallet(user)
    rule = Rule(
        user_id=user.id, wallet_id=wallet.id, split_type="fixed", value=1000
    )
    run = SplitRun(user_id=user.id, cycle="2026-12", trigger="manual")
    db.session.add_all([rule, run])
    db.session.commit()

    first = Disbursement(
        user_id=user.id, split_run_id=run.id, rule_id=rule.id, cycle="2026-12",
        destination_type="wallet", wallet_id=wallet.id,
        destination_name=wallet.name, desired_amount=1000, amount=1000,
        idempotency_key="key-1",
    )
    db.session.add(first)
    db.session.commit()

    second = Disbursement(
        user_id=user.id, split_run_id=run.id, rule_id=rule.id, cycle="2026-12",
        destination_type="wallet", wallet_id=wallet.id,
        destination_name=wallet.name, desired_amount=1000, amount=1000,
        idempotency_key="key-2",
    )
    db.session.add(second)
    commit_fails()


def test_webhook_event_ids_are_unique(app):
    first = WebhookEvent(
        provider="hepaid", event_id="evt_1", event_type="ping", signature_verified=True
    )
    db.session.add(first)
    db.session.commit()

    db.session.add(
        WebhookEvent(
            provider="hepaid", event_id="evt_1", event_type="ping", signature_verified=True
        )
    )
    commit_fails()


def test_email_addresses_are_unique(make_user):
    make_user(email="same@example.com")
    db.session.add(
        User(email="same@example.com", password_hash="x", full_name="Someone")
    )
    commit_fails()
