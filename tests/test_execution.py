import pytest

from models import Disbursement, SplitRun
from services import ledger
from services.execution import SplitNotAllowed, execute_split
from services.ports import ProviderError, TransferResult


def fund(user, amount=10_000_000, reference="va_tx_1"):
    ledger.record_pay_in(user.id, reference, amount, "Salary arrived")


def test_split_pays_a_wallet_and_a_beneficiary_in_priority_order(
    ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user, name="Rent")
    beneficiary = make_beneficiary(user)
    make_rule(user, wallet=wallet, value=2_000_000, priority=10)
    make_rule(user, beneficiary=beneficiary, value=3_000_000, priority=20)
    fund(user)
    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="success", amount=3_000_000
    )

    summary = execute_split(user, fake_provider, cycle="2026-12")

    assert summary.paid == 2
    assert summary.moved == 5_000_000
    assert summary.problems == 0
    assert ledger.collection_balance(user.id) == 5_000_000
    assert ledger.wallet_balance(wallet) == 2_000_000
    assert fake_provider.transfer_calls[0]["amount"] == 3_000_000
    assert Disbursement.query.count() == 2


def test_running_twice_never_pays_twice(
    ready_user, make_wallet, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    beneficiary = make_beneficiary(user)
    make_rule(user, wallet=wallet, value=2_000_000, priority=10)
    make_rule(user, beneficiary=beneficiary, value=3_000_000, priority=20)
    fund(user)

    execute_split(user, fake_provider, cycle="2026-12")
    second = execute_split(user, fake_provider, cycle="2026-12")

    assert second.already_ran is True
    assert len(fake_provider.transfer_calls) == 1
    assert Disbursement.query.count() == 2
    assert SplitRun.query.count() == 1


def test_pending_transfer_is_never_retried(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    make_rule(user, beneficiary=make_beneficiary(user), value=3_000_000)
    fund(user)
    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="pending", amount=3_000_000
    )

    first = execute_split(user, fake_provider, cycle="2026-12")
    second = execute_split(user, fake_provider, cycle="2026-12")

    assert first.problems == 1
    assert second.problems == 1
    assert len(fake_provider.transfer_calls) == 1
    assert Disbursement.query.one().status == "pending"


def test_failed_transfer_is_retried_with_a_new_attempt(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    make_rule(user, beneficiary=make_beneficiary(user), value=3_000_000)
    fund(user)
    fake_provider.transfer_error = ProviderError("Insufficient balance")

    first = execute_split(user, fake_provider, cycle="2026-12")
    item = Disbursement.query.one()

    assert first.problems == 1
    assert item.status == "failed"
    assert item.provider_reference.endswith("_1")
    assert ledger.collection_balance(user.id) == 10_000_000  # failure returned the money

    fake_provider.transfer_error = None
    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="success", amount=3_000_000
    )
    second = execute_split(user, fake_provider, cycle="2026-12")

    assert second.paid == 1
    assert item.status == "success"
    assert item.provider_reference.endswith("_2")
    assert len(fake_provider.transfer_calls) == 2
    assert ledger.collection_balance(user.id) == 7_000_000


def test_insufficient_money_is_partial_then_skipped(
    ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    first = make_wallet(user, name="First")
    second = make_wallet(user, name="Second")
    third = make_wallet(user, name="Third")
    make_rule(user, wallet=first, value=4_000_000, priority=10)
    make_rule(user, wallet=second, value=3_000_000, priority=20)
    make_rule(user, wallet=third, value=2_000_000, priority=30)
    fund(user, amount=5_000_000)

    summary = execute_split(user, fake_provider, cycle="2026-12")

    by_wallet = {item.wallet_id: item for item in Disbursement.query.all()}
    assert by_wallet[first.id].outcome == "full"
    assert by_wallet[first.id].amount == 4_000_000
    assert by_wallet[second.id].outcome == "partial"
    assert by_wallet[second.id].amount == 1_000_000
    assert by_wallet[third.id].outcome == "skipped"
    assert by_wallet[third.id].amount == 0
    assert summary.skipped == 1
    assert ledger.collection_balance(user.id) == 0
    assert ledger.wallet_balance(first) == 4_000_000
    assert ledger.wallet_balance(second) == 1_000_000
    assert ledger.wallet_balance(third) == 0


def test_percentage_rounds_down_and_the_remainder_stays_in_collection(
    ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, split_type="percent", value=33)
    fund(user, amount=1001)

    execute_split(user, fake_provider, cycle="2026-12")

    assert ledger.wallet_balance(wallet) == 330
    assert ledger.collection_balance(user.id) == 671


def test_provider_fee_is_recorded_once(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    make_rule(user, beneficiary=make_beneficiary(user), value=3_000_000)
    fund(user)
    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="success",
        amount=3_000_000, fee=2500,
    )

    execute_split(user, fake_provider, cycle="2026-12")

    assert ledger.collection_balance(user.id) == 10_000_000 - 3_000_000 - 2500
    assert ledger.balance(ledger.provider_fee_account(user.id)) == 2500


def test_split_is_blocked_without_kyc(make_user, make_wallet, make_rule, fake_provider):
    user = make_user()
    make_rule(user, wallet=make_wallet(user))
    fund(user)

    with pytest.raises(SplitNotAllowed):
        execute_split(user, fake_provider, cycle="2026-12")
