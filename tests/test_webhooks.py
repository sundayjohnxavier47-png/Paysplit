from models import Disbursement, PayIn, WebhookEvent
from services import ledger
from services.execution import execute_split
from services.ports import (
    ProviderEvent,
    TransactionResult,
    TransferResult,
    WebhookVerificationError,
)
from services.webhooks import handle_hepaid_webhook


def pay_in_event(account, reference="va_tx_1", event_id="evt_payin_1"):
    return ProviderEvent(
        event_id=event_id,
        event_type="virtual_account.credited",
        mode="Test",
        data={
            "transaction": {
                "id": "txn_1",
                "reference": reference,
                "virtualAccountId": account.provider_account_id,
                "paidAt": "2026-12-01T09:00:00+00:00",
                "sender": {"accountName": "BOLA ADE"},
            },
            "virtualAccount": {
                "id": account.provider_account_id,
                "reference": account.provider_reference,
            },
        },
    )


def test_pay_in_is_verified_recorded_and_triggers_one_split(
    ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000)
    account = user.collection_account
    fake_provider.webhook_event = pay_in_event(account)

    row, result = handle_hepaid_webhook({}, b"", fake_provider)

    assert result == "processed"
    assert row.status == "processed"
    assert PayIn.query.count() == 1
    pay_in = PayIn.query.one()
    assert pay_in.amount == 10_000_000
    assert pay_in.split_run_id is not None
    assert ledger.collection_balance(user.id) == 8_000_000
    assert ledger.wallet_balance(wallet) == 2_000_000
    assert Disbursement.query.count() == 1


def test_a_duplicate_webhook_is_processed_only_once(
    ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000)
    account = user.collection_account
    fake_provider.webhook_event = pay_in_event(account)

    handle_hepaid_webhook({}, b"", fake_provider)
    _row, second = handle_hepaid_webhook({}, b"", fake_provider)

    assert second == "duplicate"
    assert WebhookEvent.query.count() == 1
    assert PayIn.query.count() == 1
    assert Disbursement.query.count() == 1
    assert ledger.collection_balance(user.id) == 8_000_000


def test_a_pay_in_that_the_provider_does_not_confirm_is_ignored(
    ready_user, fake_provider
):
    user = ready_user()
    account = user.collection_account
    fake_provider.transaction_result = TransactionResult(
        provider_reference="va_tx_1", provider_id="txn_1", status="failed",
        amount=10_000_000, amount_paid=0, currency="NGN",
        virtual_account_id=account.provider_account_id,
    )
    fake_provider.webhook_event = pay_in_event(account)

    _row, result = handle_hepaid_webhook({}, b"", fake_provider)

    assert result == "ignored"
    assert PayIn.query.count() == 0
    assert ledger.collection_balance(user.id) == 0


def test_transfer_webhook_updates_the_disbursement(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    make_rule(user, beneficiary=make_beneficiary(user), value=3_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="pending", amount=3_000_000
    )
    execute_split(user, fake_provider, cycle="2026-12")
    item = Disbursement.query.one()

    fake_provider.webhook_event = ProviderEvent(
        event_id="evt_transfer_1",
        event_type="transfer.succeeded",
        mode="Test",
        data={
            "id": "trf_id",
            "reference": item.provider_reference,
            "status": "Succeeded",
            "amount": 3_000_000,
            "fee": 1500,
        },
    )

    _row, result = handle_hepaid_webhook({}, b"", fake_provider)

    assert result == "processed"
    assert item.status == "success"
    assert ledger.collection_balance(user.id) == 10_000_000 - 3_000_000 - 1500
    assert ledger.balance(ledger.beneficiary_payout_account(user.id)) == 3_000_000
    assert ledger.balance(ledger.transfer_in_progress_account(user.id)) == 0


def test_unknown_events_are_ignored(ready_user, fake_provider):
    ready_user()
    fake_provider.webhook_event = ProviderEvent(
        event_id="evt_unknown", event_type="wallet.credited", data={}
    )

    _row, result = handle_hepaid_webhook({}, b"", fake_provider)

    assert result == "ignored"


def test_webhook_route_rejects_a_bad_signature(client, fake_provider):
    def refuse(_headers, _body):
        raise WebhookVerificationError("bad signature")

    fake_provider.handle_webhook = refuse

    response = client.post("/webhooks/hepaid", data=b"{}")

    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid signature"}


def test_webhook_route_accepts_a_verified_event(
    client, ready_user, fake_provider
):
    user = ready_user()
    account = user.collection_account
    fake_provider.webhook_event = pay_in_event(account)

    response = client.post("/webhooks/hepaid", data=b"{}")

    assert response.status_code == 200
    assert response.get_json() == {"status": "processed"}
