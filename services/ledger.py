"""Double-entry ledger.

Rule: every transaction adds up to zero. A debit is recorded against one
account and an equal credit against another. Entries are never changed after
they are written; balances are always calculated from the entries.

Sign convention:
  asset and expense accounts rise with debits;
  income, liability and equity accounts rise with credits.
"""

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import LedgerAccount, LedgerEntry, LedgerTransaction, db

ASSET = "asset"
EXPENSE = "expense"
INCOME = "income"
LIABILITY = "liability"
EQUITY = "equity"

DEBIT = "debit"
CREDIT = "credit"


def _code(user_id, kind, wallet_id=None):
    if wallet_id is not None:
        return "user:{}:wallet:{}".format(user_id, wallet_id)
    return "user:{}:{}".format(user_id, kind)


def get_account(user_id, kind, wallet_id=None):
    return LedgerAccount.query.filter_by(code=_code(user_id, kind, wallet_id)).first()


def ensure_account(user_id, kind, account_type, name, wallet_id=None):
    account = get_account(user_id, kind, wallet_id)
    if account is not None:
        return account
    account = LedgerAccount(
        user_id=user_id,
        wallet_id=wallet_id,
        code=_code(user_id, kind, wallet_id),
        name=name,
        account_type=account_type,
        currency="NGN",
    )
    db.session.add(account)
    db.session.flush()
    return account


def collection_account(user_id):
    return ensure_account(user_id, "collection", ASSET, "Collection account")


def salary_income_account(user_id):
    return ensure_account(user_id, "salary_income", INCOME, "Salary income")


def wallet_account(wallet):
    return ensure_account(
        wallet.user_id, "wallet", ASSET, "Savings: " + wallet.name, wallet_id=wallet.id
    )


def beneficiary_payout_account(user_id):
    return ensure_account(user_id, "beneficiary_payout", EXPENSE, "Beneficiary payouts")


def transfer_in_progress_account(user_id):
    return ensure_account(user_id, "transfer_in_progress", ASSET, "Transfers in progress")


def provider_fee_account(user_id):
    return ensure_account(user_id, "provider_fee", EXPENSE, "Provider fees")


def post(user_id, kind, reference, description, lines, commit=True):
    """Write one balanced transaction.

    `lines` is a list of (account, direction, amount_kobo). Returns the existing
    transaction when the same reference is posted twice, which makes retries safe.
    """
    existing = LedgerTransaction.query.filter_by(reference=reference).first()
    if existing is not None:
        return existing

    debit_total = 0
    credit_total = 0
    for _account, direction, amount in lines:
        if direction not in (DEBIT, CREDIT):
            raise ValueError("Unknown ledger direction: {}".format(direction))
        if not isinstance(amount, int) or amount <= 0:
            raise ValueError("Ledger amounts must be positive whole kobo.")
        if direction == DEBIT:
            debit_total += amount
        else:
            credit_total += amount

    if debit_total == 0:
        raise ValueError("A ledger transaction needs at least one line.")
    if debit_total != credit_total:
        raise ValueError(
            "Ledger transaction is not balanced: debits {} != credits {}.".format(
                debit_total, credit_total
            )
        )

    transaction = LedgerTransaction(
        user_id=user_id, kind=kind, reference=reference, description=description
    )
    db.session.add(transaction)
    db.session.flush()  # gives the transaction an id

    for account, direction, amount in lines:
        db.session.add(
            LedgerEntry(
                transaction_id=transaction.id,
                account_id=account.id,
                direction=direction,
                amount=amount,
            )
        )

    if commit:
        try:
            db.session.commit()
        except IntegrityError:
            # Another worker posted the same reference first. Return its work.
            db.session.rollback()
            existing = LedgerTransaction.query.filter_by(reference=reference).first()
            if existing is not None:
                return existing
            raise
    return transaction


def balance(account):
    if account is None:
        return 0
    rows = (
        db.session.query(
            LedgerEntry.direction, func.coalesce(func.sum(LedgerEntry.amount), 0)
        )
        .filter(LedgerEntry.account_id == account.id)
        .group_by(LedgerEntry.direction)
        .all()
    )
    totals = {direction: int(amount) for direction, amount in rows}
    debits = totals.get(DEBIT, 0)
    credits = totals.get(CREDIT, 0)
    if account.account_type in (ASSET, EXPENSE):
        return debits - credits
    return credits - debits


def collection_balance(user_id):
    return balance(get_account(user_id, "collection"))


def wallet_balance(wallet):
    return balance(get_account(wallet.user_id, "wallet", wallet_id=wallet.id))


# ---------- named postings used by the split engine ----------

def record_pay_in(user_id, reference, amount, description):
    return post(
        user_id, "pay_in", "payin:" + reference, description,
        [
            (collection_account(user_id), DEBIT, amount),
            (salary_income_account(user_id), CREDIT, amount),
        ],
    )


def record_wallet_move(user_id, wallet, amount, reference, description):
    return post(
        user_id, "wallet_move", reference, description,
        [
            (wallet_account(wallet), DEBIT, amount),
            (collection_account(user_id), CREDIT, amount),
        ],
    )


def record_transfer_initiated(user_id, amount, reference, description):
    return post(
        user_id, "transfer_initiated", reference, description,
        [
            (transfer_in_progress_account(user_id), DEBIT, amount),
            (collection_account(user_id), CREDIT, amount),
        ],
    )


def record_transfer_success(user_id, amount, reference, description):
    return post(
        user_id, "transfer_success", reference, description,
        [
            (beneficiary_payout_account(user_id), DEBIT, amount),
            (transfer_in_progress_account(user_id), CREDIT, amount),
        ],
    )


def record_transfer_failure(user_id, amount, reference, description):
    return post(
        user_id, "transfer_failure", reference, description,
        [
            (collection_account(user_id), DEBIT, amount),
            (transfer_in_progress_account(user_id), CREDIT, amount),
        ],
    )


def record_transfer_reversal(user_id, amount, reference, description):
    """A successful transfer came back after the bank reversed it.

    The payout expense is undone and the money returns to the collection
    account, so the books stop claiming the beneficiary was paid.
    """
    return post(
        user_id, "transfer_reversal", reference, description,
        [
            (collection_account(user_id), DEBIT, amount),
            (beneficiary_payout_account(user_id), CREDIT, amount),
        ],
    )


def record_provider_fee(user_id, amount, reference, description):
    return post(
        user_id, "provider_fee", reference, description,
        [
            (provider_fee_account(user_id), DEBIT, amount),
            (collection_account(user_id), CREDIT, amount),
        ],
    )
