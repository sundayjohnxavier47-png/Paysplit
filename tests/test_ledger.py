import pytest

from models import LedgerEntry, LedgerTransaction, db
from services import ledger


def totals(transaction):
    debits = sum(e.amount for e in transaction.entries if e.direction == "debit")
    credits = sum(e.amount for e in transaction.entries if e.direction == "credit")
    return debits, credits


def test_pay_in_raises_collection_balance_and_is_balanced(make_user):
    user = make_user()

    transaction = ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary arrived")

    assert ledger.collection_balance(user.id) == 10_000_000
    assert len(transaction.entries) == 2
    assert totals(transaction) == (10_000_000, 10_000_000)
    assert ledger.balance(ledger.salary_income_account(user.id)) == 10_000_000


def test_wallet_move_reduces_collection_and_raises_wallet(make_user, make_wallet):
    user = make_user()
    wallet = make_wallet(user)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary arrived")

    ledger.record_wallet_move(
        user.id, wallet, 3_000_000, "wallet:Rent:2026-12", "Move to Rent"
    )

    assert ledger.collection_balance(user.id) == 7_000_000
    assert ledger.wallet_balance(wallet) == 3_000_000


def test_external_transfer_lifecycle_is_balanced(make_user):
    user = make_user()
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary arrived")

    ledger.record_transfer_initiated(
        user.id, 4_000_000, "trf:1:init", "Send to Mother"
    )
    assert ledger.collection_balance(user.id) == 6_000_000
    assert ledger.balance(ledger.transfer_in_progress_account(user.id)) == 4_000_000

    ledger.record_transfer_success(
        user.id, 4_000_000, "trf:1:success", "Send to Mother"
    )
    assert ledger.balance(ledger.transfer_in_progress_account(user.id)) == 0
    assert ledger.balance(ledger.beneficiary_payout_account(user.id)) == 4_000_000
    assert ledger.collection_balance(user.id) == 6_000_000


def test_failed_transfer_returns_money_to_collection(make_user):
    user = make_user()
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary arrived")
    ledger.record_transfer_initiated(user.id, 2_000_000, "trf:2:init", "Send")
    ledger.record_transfer_failure(user.id, 2_000_000, "trf:2:fail", "Send")

    assert ledger.collection_balance(user.id) == 10_000_000
    assert ledger.balance(ledger.transfer_in_progress_account(user.id)) == 0


def test_unbalanced_posting_is_refused(make_user):
    user = make_user()
    collection = ledger.collection_account(user.id)
    income = ledger.salary_income_account(user.id)

    with pytest.raises(ValueError, match="not balanced"):
        ledger.post(
            user.id, "test", "bad:1", "Broken transaction",
            [(collection, "debit", 100), (income, "credit", 99)],
        )
    db.session.rollback()


def test_the_same_reference_is_posted_only_once(make_user):
    user = make_user()

    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary arrived")
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary arrived again")

    assert LedgerTransaction.query.count() == 1
    assert ledger.collection_balance(user.id) == 10_000_000


def test_entries_are_immutable(make_user):
    user = make_user()
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary arrived")
    entry = LedgerEntry.query.first()

    entry.amount = 1
    with pytest.raises(ValueError, match="immutable"):
        db.session.commit()
    db.session.rollback()

    db.session.delete(LedgerEntry.query.first())
    with pytest.raises(ValueError, match="immutable"):
        db.session.commit()
    db.session.rollback()


def test_every_transaction_stays_balanced(make_user, make_wallet):
    user = make_user()
    wallet = make_wallet(user)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    ledger.record_wallet_move(user.id, wallet, 1_000_000, "wallet:1", "Savings")
    ledger.record_transfer_initiated(user.id, 2_000_000, "trf:1:init", "Send")
    ledger.record_transfer_success(user.id, 2_000_000, "trf:1:ok", "Send")

    for transaction in LedgerTransaction.query.all():
        debits, credits = totals(transaction)
        assert debits == credits
