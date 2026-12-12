"""Compare our records with the provider and resolve unknown outcomes.

Pending external transfers are never guessed. We ask the provider what really
happened, then apply that answer to the same idempotent ledger references.
"""

from models import CollectionAccount, Disbursement, db
from services.execution import apply_transfer_status
from services.ports import ProviderError, ProviderUnavailable


def _is_missing(error):
    return error.status_code == 404 or error.code == "not_found"


def reconcile_pending_transfers(provider, limit=50):
    items = (
        Disbursement.query.filter(
            Disbursement.status.in_(("pending", "retrying", "success")),
            Disbursement.provider_reference.isnot(None),
        )
        .order_by(Disbursement.updated_at)
        .limit(limit)
        .all()
    )
    resolved = 0
    for item in items:
        try:
            result = provider.get_transfer(item.provider_reference)
        except ProviderError as exc:
            # Only a "not found" means the transfer really does not exist.
            if _is_missing(exc):
                apply_transfer_status(
                    item.user, item, "failed", "The provider has no record of this transfer."
                )
                resolved += 1
            continue
        except ProviderUnavailable:
            continue
        # A success row is only re-checked to catch a later reversal; applying a
        # matching "success" again is a harmless no-op.
        if result.status in ("success", "failed", "reversed"):
            apply_transfer_status(
                item.user, item, result.status, result.failure_reason, result.fee
            )
            resolved += 1
    return {"checked": len(items), "resolved": resolved}


def reconcile_collection_accounts(provider, limit=20):
    accounts = (
        CollectionAccount.query.filter(
            CollectionAccount.status.in_(("pending", "active"))
        )
        .order_by(CollectionAccount.updated_at)
        .limit(limit)
        .all()
    )
    changed = 0
    for account in accounts:
        try:
            result = provider.get_collection_account(account.provider_reference)
        except ProviderError as exc:
            if _is_missing(exc):
                account.status = "failed"
                account.failure_reason = "The provider has no record of this account."
                db.session.commit()
                changed += 1
            continue
        except ProviderUnavailable:
            continue

        if result.status != account.status:
            account.status = result.status
            changed += 1
        if result.failure_reason:
            account.failure_reason = result.failure_reason[:300]
        if result.accounts:
            first = result.accounts[0]
            account.bank_name = first.bank_name or account.bank_name
            account.bank_code = first.bank_code or account.bank_code
            account.account_number = first.account_number or account.account_number
            account.account_name = first.account_name or account.account_name
            changed += 1
        db.session.commit()
    return {"checked": len(accounts), "changed": changed}


def find_mismatches(provider, limit=50):
    """Return human-readable differences between our records and the provider."""
    mismatches = []

    items = (
        Disbursement.query.filter(
            Disbursement.provider_reference.isnot(None),
            Disbursement.status.in_(("success", "failed", "reversed")),
        )
        .order_by(Disbursement.updated_at.desc())
        .limit(limit)
        .all()
    )
    for item in items:
        try:
            result = provider.get_transfer(item.provider_reference)
        except ProviderError as exc:
            mismatches.append(
                "Disbursement {}: provider error {}".format(item.id, exc)
            )
            continue
        except ProviderUnavailable:
            continue
        if result.status != item.status:
            mismatches.append(
                "Disbursement {}: we say {}, provider says {}".format(
                    item.id, item.status, result.status
                )
            )
        if result.amount and result.amount != item.amount:
            mismatches.append(
                "Disbursement {}: we sent {}, provider has {}".format(
                    item.id, item.amount, result.amount
                )
            )

    accounts = (
        CollectionAccount.query.filter_by(status="active")
        .order_by(CollectionAccount.updated_at.desc())
        .limit(limit)
        .all()
    )
    for account in accounts:
        try:
            result = provider.get_collection_account(account.provider_reference)
        except ProviderError as exc:
            mismatches.append(
                "Collection account {}: provider error {}".format(account.id, exc)
            )
            continue
        except ProviderUnavailable:
            continue
        if result.status != account.status:
            mismatches.append(
                "Collection account {}: we say {}, provider says {}".format(
                    account.id, account.status, result.status
                )
            )
        if result.accounts and result.accounts[0].account_number != account.account_number:
            mismatches.append(
                "Collection account {}: number {} vs provider {}".format(
                    account.id, account.account_number, result.accounts[0].account_number
                )
            )

    return mismatches


def run_reconciliation(provider):
    return {
        "transfers": reconcile_pending_transfers(provider),
        "collection_accounts": reconcile_collection_accounts(provider),
        "mismatches": find_mismatches(provider),
    }
