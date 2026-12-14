"""Tests for the labelled demo mode end to end.

These exercise the complete journey against the simulation providers: demo KYC,
demo collection account, simulated salary, split execution, duplicate guards and
a simulated failed transfer.
"""

import io

from models import CollectionAccount, Disbursement, KycRecord, PayIn, SplitRun, db
from services import ledger
from services.providers.demo import DemoPaymentProvider, DemoVerificationProvider
from services.splitting import current_cycle


def login(client, user, password="longenough1"):
    return client.post("/login", data={"email": user.email, "password": password})


def use_demo(app, *, payments=True, kyc=True):
    if payments:
        app.config["PAYMENTS_MODE"] = "demo"
        app.extensions["payment_provider"] = DemoPaymentProvider()
    if kyc:
        app.config["KYC_MODE"] = "demo"
        app.extensions["verification_provider"] = DemoVerificationProvider()


def upload_kyc(client):
    return client.post(
        "/kyc",
        data={
            "id_type": "bvn",
            "id_number": "22222222222",
            "selfie": (io.BytesIO(b"demo-image"), "selfie.jpg"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )


def test_demo_kyc_is_approved_and_clearly_labelled(client, app, make_user):
    use_demo(app)
    user = make_user()
    login(client, user)

    response = upload_kyc(client)

    assert b"DEMO verification approved" in response.data
    assert b"not a real Dojah verification" in response.data
    record = KycRecord.query.filter_by(user_id=user.id).one()
    assert record.status == "approved"
    assert record.provider_reference.startswith("demo_kyc_")


def test_demo_collection_account_is_created_and_labelled(client, app, make_user, approve_kyc):
    use_demo(app)
    user = make_user()
    approve_kyc(user)
    login(client, user)

    response = client.post(
        "/collection-account", data={"id_number": "22222222222"}, follow_redirects=True
    )

    assert b"DEMO collection account created" in response.data
    account = CollectionAccount.query.filter_by(user_id=user.id).one()
    assert account.status == "active"
    assert account.provider_reference.startswith("demo_")


def test_demo_salary_split_balances_and_duplicate_guard(
    client, app, ready_user, make_wallet, make_beneficiary, make_rule
):
    use_demo(app)
    user = ready_user()
    wallet = make_wallet(user, name="Rent")
    beneficiary = make_beneficiary(user)
    make_rule(user, wallet=wallet, split_type="percent", value=10, priority=10)
    make_rule(user, beneficiary=beneficiary, value=10_000_000, priority=20)
    login(client, user)

    received = client.post(
        "/demo/pay-in", data={"amount": "600000.00"}, follow_redirects=True
    )
    assert b"DEMO salary" in received.data
    assert PayIn.query.filter_by(user_id=user.id).count() == 1
    assert ledger.collection_balance(user.id) == 60_000_000

    first = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )
    assert b"Split for" in first.data
    assert ledger.wallet_balance(wallet) == 6_000_000

    items = Disbursement.query.filter_by(split_run_id=Disbursement.query.first().split_run_id).all()
    assert len(items) == 2
    assert {item.status for item in items} == {"success"}
    transfer = [item for item in items if item.destination_type == "beneficiary"][0]
    assert transfer.provider_reference.startswith("demo_paysplit_")

    # A second run in the same cycle must not pay anyone twice.
    second = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )
    assert b"already run" in second.data
    assert Disbursement.query.count() == 2


def test_demo_failed_transfer_is_recorded_and_money_returns(
    client, app, ready_user, make_beneficiary, make_rule
):
    use_demo(app)
    user = ready_user()
    beneficiary = make_beneficiary(user)
    make_rule(user, beneficiary=beneficiary, value=10_000_000)
    login(client, user)
    client.post("/demo/pay-in", data={"amount": "600000.00"})

    response = client.post(
        "/split",
        data={"password": "longenough1", "simulate_failure": "on"},
        follow_redirects=True,
    )

    item = Disbursement.query.filter_by(destination_type="beneficiary").one()
    assert item.status == "failed"
    assert "DEMO" in (item.failure_reason or "")
    # The refused transfer put the money back in the collection account.
    assert ledger.collection_balance(user.id) == 60_000_000
    assert b"need attention" in response.data


def test_mode_banner_reports_demo_or_real(client, app, make_user):
    user = make_user()
    login(client, user)

    app.config["PAYMENTS_MODE"] = "demo"
    app.config["KYC_MODE"] = "demo"
    assert b"DEMO MODE" in client.get("/dashboard").data

    app.config["PAYMENTS_MODE"] = "real"
    app.config["KYC_MODE"] = "real"
    assert b"REAL SANDBOX MODE" in client.get("/dashboard").data


def test_demo_pay_in_is_unavailable_in_real_mode(client, app, ready_user):
    user = ready_user()
    login(client, user)
    app.config["PAYMENTS_MODE"] = "real"

    assert client.post("/demo/pay-in", data={"amount": "1000"}).status_code == 404


def test_split_with_no_active_rules_is_refused_and_does_not_lock_the_cycle(
    client, app, ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    login(client, user)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    db.session.commit()

    refused = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )
    assert b"Add at least one active split rule" in refused.data
    # No run was created, so the real split is still possible.
    assert SplitRun.query.filter_by(user_id=user.id).count() == 0

    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000)

    ran = client.post("/split", data={"password": "longenough1"}, follow_redirects=True)
    assert b"Split for" in ran.data
    assert Disbursement.query.count() == 1
    assert ledger.wallet_balance(wallet) == 2_000_000


def test_a_paused_rule_does_not_create_a_blocking_run(
    client, app, ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000, active=False)
    login(client, user)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    db.session.commit()

    response = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )

    assert b"Add at least one active split rule" in response.data
    assert SplitRun.query.filter_by(user_id=user.id).count() == 0


def test_an_empty_completed_run_is_reopened_instead_of_blocking(
    client, app, ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000)
    login(client, user)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")

    # Simulate the bug: a completed run with no payments, created before rules
    # existed.
    db.session.add(
        SplitRun(
            user_id=user.id,
            cycle=current_cycle(),
            trigger="manual",
            base_amount=0,
            status="completed",
        )
    )
    db.session.commit()

    response = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )

    assert b"Split for" in response.data
    assert Disbursement.query.count() == 1
    assert ledger.wallet_balance(wallet) == 2_000_000
    assert SplitRun.query.filter_by(user_id=user.id).count() == 1


def test_a_completed_run_of_only_skipped_payments_is_reopened(
    client, app, ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    rule = make_rule(user, wallet=wallet, value=2_000_000)
    login(client, user)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")

    run = SplitRun(
        user_id=user.id,
        cycle=current_cycle(),
        trigger="manual",
        base_amount=0,
        status="completed",
    )
    db.session.add(run)
    db.session.flush()
    db.session.add(
        Disbursement(
            user_id=user.id,
            split_run_id=run.id,
            rule_id=rule.id,
            cycle=current_cycle(),
            destination_type="wallet",
            wallet_id=wallet.id,
            destination_name=wallet.name,
            desired_amount=2_000_000,
            amount=0,
            status="skipped",
            outcome="skipped",
            idempotency_key="skipped_row_1",
        )
    )
    db.session.commit()

    response = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )

    assert b"Split for" in response.data
    assert ledger.wallet_balance(wallet) == 2_000_000
    assert Disbursement.query.filter_by(user_id=user.id).count() == 1
    assert Disbursement.query.one().status == "success"
