import io

from models import AuditLog, Rule, Wallet
from services import ledger


def login(client, user):
    return client.post(
        "/login", data={"email": user.email, "password": "longenough1"}
    )


def test_login_and_setup_changes_are_audited(client, make_user):
    user = make_user()
    login(client, user)

    client.post("/wallets", data={"name": "Rent", "target_amount": ""})
    wallet = Wallet.query.filter_by(user_id=user.id).one()
    client.post(
        "/rules/new",
        data={
            "destination": "wallet:{}".format(wallet.id),
            "split_type": "fixed",
            "value": "1000",
            "priority": "10",
            "active": "on",
        },
    )

    actions = {
        row.action
        for row in AuditLog.query.filter_by(user_id=user.id).all()
    }
    assert "login" in actions
    assert "wallet_created" in actions
    assert "rule_created" in actions
    assert Rule.query.count() == 1


def test_manual_split_is_audited(
    client, ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    make_rule(user, wallet=make_wallet(user), value=2_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    login(client, user)

    client.post("/split", data={"password": "longenough1"})

    assert AuditLog.query.filter_by(
        user_id=user.id, action="split_run_manual"
    ).count() == 1


def test_kyc_audit_does_not_store_the_identity_number(
    client, make_user, fake_verification
):
    user = make_user()
    login(client, user)

    client.post(
        "/kyc",
        data={
            "id_type": "bvn",
            "id_number": "22222222222",
            "selfie": (io.BytesIO(b"fake-image"), "selfie.jpg"),
        },
        content_type="multipart/form-data",
    )

    row = AuditLog.query.filter_by(user_id=user.id, action="kyc_approved").one()
    assert row.detail is None
    assert "22222222222" not in (row.detail or "")
