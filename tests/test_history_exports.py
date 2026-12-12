from models import Disbursement, SplitRun, db
from services import ledger
from services.execution import execute_split


def make_two_payments(
    client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user, name="Rent")
    beneficiary = make_beneficiary(user, name="Mother")
    make_rule(user, wallet=wallet, value=2_000_000, priority=10)
    make_rule(user, beneficiary=beneficiary, value=3_000_000, priority=20)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    execute_split(user, fake_provider, cycle="2026-12")
    client.post("/login", data={"email": user.email, "password": "longenough1"})
    return user


def test_history_shows_both_destinations(
    client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    make_two_payments(
        client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
    )

    response = client.get("/history")

    assert b"Rent" in response.data
    assert b"Mother" in response.data


def test_history_filters_by_destination(
    client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    make_two_payments(
        client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
    )

    response = client.get("/history?destination=wallet")

    assert b"Rent" in response.data
    assert b"Mother" not in response.data


def test_history_filters_by_status(
    client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    make_two_payments(
        client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
    )

    response = client.get("/history?status=success")
    assert b"Rent" in response.data

    response = client.get("/history?status=failed")
    assert b"No payments match" in response.data


def test_history_is_paginated(client, make_user, make_wallet, make_rule):
    user = make_user()
    wallet = make_wallet(user)
    rule = make_rule(user, wallet=wallet)

    for index in range(21):
        year = 2026 + index // 12
        month = index % 12 + 1
        cycle = "{}-{:02d}".format(year, month)
        run = SplitRun(user_id=user.id, cycle=cycle, trigger="manual", status="completed")
        db.session.add(run)
        db.session.flush()
        db.session.add(
            Disbursement(
                user_id=user.id,
                split_run_id=run.id,
                rule_id=rule.id,
                cycle=cycle,
                destination_type="wallet",
                wallet_id=wallet.id,
                destination_name="Rent",
                desired_amount=1000,
                amount=1000,
                status="success",
                outcome="full",
                idempotency_key="page-key-{}".format(index),
            )
        )
    db.session.commit()
    client.post("/login", data={"email": user.email, "password": "longenough1"})

    first = client.get("/history")
    second = client.get("/history?page=2")

    assert b"Page 1 of 2" in first.data
    assert b"Page 2 of 2" in second.data


def test_csv_statement(
    client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    make_two_payments(
        client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
    )

    response = client.get("/statements.csv")

    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    body = response.data.decode()
    assert "Destination" in body
    assert "Rent" in body
    assert "Mother" in body


def test_json_export_contains_own_data_and_no_password(
    client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    user = make_two_payments(
        client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
    )

    response = client.get("/export.json")
    data = response.get_json()

    assert response.status_code == 200
    assert data["user"]["email"] == user.email
    assert len(data["wallets"]) == 1
    assert len(data["disbursements"]) == 2
    assert "password_hash" not in response.get_data(as_text=True)


def test_transaction_detail_and_receipt(
    client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    user = make_two_payments(
        client, ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
    )
    item = Disbursement.query.filter_by(user_id=user.id).first()

    detail = client.get("/disbursements/{}".format(item.id))
    receipt = client.get("/disbursements/{}/receipt".format(item.id))

    assert detail.status_code == 200
    assert b"Ledger movements" in detail.data
    assert b"Collection account" in detail.data
    assert receipt.status_code == 200
    assert b"Payment receipt" in receipt.data


def test_another_user_cannot_read_a_disbursement(
    client, ready_user, make_user, make_wallet, make_rule, fake_provider
):
    owner = ready_user()
    wallet = make_wallet(owner)
    make_rule(owner, wallet=wallet, value=2_000_000)
    ledger.record_pay_in(owner.id, "va_tx_1", 10_000_000, "Salary")
    execute_split(owner, fake_provider, cycle="2026-12")
    item = Disbursement.query.filter_by(user_id=owner.id).one()

    other = make_user(email="other@example.com")
    client.post(
        "/login", data={"email": other.email, "password": "longenough1"}
    )

    assert client.get("/disbursements/{}".format(item.id)).status_code == 404
    assert client.get("/disbursements/{}/receipt".format(item.id)).status_code == 404
