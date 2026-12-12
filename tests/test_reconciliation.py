from models import Disbursement
from services import ledger
from services.execution import execute_split
from services.ports import (
    CollectionAccountResult,
    ProviderBankAccount,
    ProviderError,
    TransferResult,
)
from services.reconciliation import (
    find_mismatches,
    reconcile_collection_accounts,
    reconcile_pending_transfers,
)


def pending_transfer(user, make_beneficiary, make_rule, fake_provider):
    make_rule(user, beneficiary=make_beneficiary(user), value=3_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="pending", amount=3_000_000
    )
    execute_split(user, fake_provider, cycle="2026-12")
    return Disbursement.query.one()


def test_pending_transfer_is_resolved_from_the_provider(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    item = pending_transfer(user, make_beneficiary, make_rule, fake_provider)
    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="success", amount=3_000_000
    )

    result = reconcile_pending_transfers(fake_provider)

    assert result == {"checked": 1, "resolved": 1}
    assert item.status == "success"
    assert ledger.collection_balance(user.id) == 7_000_000
    assert ledger.balance(ledger.transfer_in_progress_account(user.id)) == 0
    assert ledger.balance(ledger.beneficiary_payout_account(user.id)) == 3_000_000


def test_a_pending_transfer_the_provider_never_saw_is_failed_and_reversed(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    item = pending_transfer(user, make_beneficiary, make_rule, fake_provider)

    def not_found(_reference):
        raise ProviderError("Transfer not found", code="not_found", status_code=404)

    fake_provider.get_transfer = not_found

    result = reconcile_pending_transfers(fake_provider)

    assert result == {"checked": 1, "resolved": 1}
    assert item.status == "failed"
    assert ledger.collection_balance(user.id) == 10_000_000
    assert ledger.balance(ledger.transfer_in_progress_account(user.id)) == 0


def test_mismatches_are_reported(ready_user, make_beneficiary, make_rule, fake_provider):
    user = ready_user()
    make_rule(user, beneficiary=make_beneficiary(user), value=3_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    execute_split(user, fake_provider, cycle="2026-12")

    fake_provider.transfer_result = TransferResult(
        provider_reference="trf", provider_id="id", status="failed",
        amount=2_000_000, failure_reason="Failed at the bank",
    )

    mismatches = find_mismatches(fake_provider)

    assert any("we say success, provider says failed" in line for line in mismatches)
    assert any("we sent 3000000, provider has 2000000" in line for line in mismatches)


def test_collection_account_is_refreshed(
    make_user, approve_kyc, make_collection_account, fake_provider
):
    user = make_user()
    approve_kyc(user)
    account = make_collection_account(user, status="pending", reference="va_user")
    fake_provider.get_collection_account = lambda reference: CollectionAccountResult(
        provider_reference=reference,
        provider_id="va_id",
        status="active",
        account_name="Ada Obi",
        accounts=(
            ProviderBankAccount(
                bank_code="50515", bank_name="Moniepoint",
                account_number="9999999999", account_name="Ada Obi",
            ),
        ),
    )

    result = reconcile_collection_accounts(fake_provider)

    assert result == {"checked": 1, "changed": 2}
    assert account.status == "active"
    assert account.account_number == "9999999999"
