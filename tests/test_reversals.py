"""Tests for transfer reversals and the webhook mode guard.

A reversal is money that left and then came back. It must be its own ledger
movement, must happen only once, and must never trigger a second payment.
"""

from models import Disbursement
from services import ledger
from services.execution import apply_transfer_status, execute_split
from services.ports import ProviderError, ProviderEvent, TransferResult
from services.webhooks import handle_hepaid_webhook


def paid_transfer(user, make_beneficiary, make_rule, fake_provider, amount=3_000_000):
    make_rule(user, beneficiary=make_beneficiary(user), value=amount)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="success", amount=amount
    )
    execute_split(user, fake_provider, cycle="2026-12")
    return Disbursement.query.one()


def test_reversal_undoes_a_successful_transfer(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    item = paid_transfer(user, make_beneficiary, make_rule, fake_provider)
    assert ledger.collection_balance(user.id) == 7_000_000

    apply_transfer_status(user, item, "reversed", "Beneficiary bank returned the funds")

    assert item.status == "reversed"
    # The money is back, and the payout expense is undone.
    assert ledger.collection_balance(user.id) == 10_000_000
    assert ledger.balance(ledger.beneficiary_payout_account(user.id)) == 0
    assert ledger.balance(ledger.transfer_in_progress_account(user.id)) == 0


def test_a_reversal_is_posted_only_once(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    item = paid_transfer(user, make_beneficiary, make_rule, fake_provider)

    apply_transfer_status(user, item, "reversed", "first webhook")
    apply_transfer_status(user, item, "reversed", "duplicate webhook")

    assert ledger.collection_balance(user.id) == 10_000_000


def test_a_reversal_webhook_reaches_the_disbursement(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    item = paid_transfer(user, make_beneficiary, make_rule, fake_provider)

    fake_provider.webhook_event = ProviderEvent(
        event_id="evt_reversed_1",
        event_type="transfer.reversed",
        mode="Test",
        data={
            "reference": item.provider_reference,
            "status": "Reversed",
            "amount": 3_000_000,
            "failureReason": "Account closed at receiving bank",
        },
    )

    _row, result = handle_hepaid_webhook({}, b"", fake_provider)

    assert result == "processed"
    assert item.status == "reversed"
    assert ledger.collection_balance(user.id) == 10_000_000


def test_a_reversal_event_without_a_status_field_is_still_applied(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    """The event type says "reversed"; a missing status must not drop it."""
    user = ready_user()
    item = paid_transfer(user, make_beneficiary, make_rule, fake_provider)

    fake_provider.webhook_event = ProviderEvent(
        event_id="evt_reversed_2",
        event_type="transfer.reversed",
        mode="Test",
        data={
            "reference": item.provider_reference,
            "amount": 3_000_000,
        },
    )

    _row, result = handle_hepaid_webhook({}, b"", fake_provider)

    assert result == "processed"
    assert item.status == "reversed"
    assert ledger.collection_balance(user.id) == 10_000_000


def test_a_reversed_row_is_not_retried_in_the_same_cycle(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    item = paid_transfer(user, make_beneficiary, make_rule, fake_provider)
    apply_transfer_status(user, item, "reversed", "returned")

    calls_before = len(fake_provider.transfer_calls)
    execute_split(user, fake_provider, cycle="2026-12")

    # No second payment attempt was made for a row that already moved money.
    assert len(fake_provider.transfer_calls) == calls_before
    assert item.status == "reversed"


def test_a_webhook_for_the_other_mode_is_ignored(
    ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000)

    # The test key is fake ("hp_test_..."), so a Live event must be rejected.
    fake_provider.webhook_event = ProviderEvent(
        event_id="evt_live_1",
        event_type="ping",
        mode="Live",
        data={},
    )

    _row, result = handle_hepaid_webhook({}, b"", fake_provider)

    assert result == "ignored"


def test_a_reversal_that_never_paid_does_nothing(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    make_rule(user, beneficiary=make_beneficiary(user), value=3_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    fake_provider.transfer_error = ProviderError("Refused")
    execute_split(user, fake_provider, cycle="2026-12")
    item = Disbursement.query.one()
    assert item.status == "failed"

    apply_transfer_status(user, item, "reversed", "should not apply")

    assert item.status == "failed"
    assert ledger.collection_balance(user.id) == 10_000_000
