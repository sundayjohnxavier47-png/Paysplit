"""Verify, store and process provider webhooks.

At-least-once delivery is assumed: every event id is stored once, and all the
money work it triggers is idempotent.
"""

from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError

from models import CollectionAccount, Disbursement, PayIn, User, WebhookEvent, db, utcnow
from services import ledger
from services.execution import SplitNotAllowed, apply_transfer_status, execute_split
from services.status import normalise_transfer_status


def parse_timestamp(value):
    if not value:
        return utcnow()
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return utcnow()
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def record_event(provider_name, event):
    """Store an event exactly once. Returns (row, was_duplicate)."""
    existing = WebhookEvent.query.filter_by(
        provider=provider_name, event_id=event.event_id
    ).first()
    if existing is not None:
        return existing, True

    row = WebhookEvent(
        provider=provider_name,
        event_id=event.event_id,
        event_type=event.event_type,
        signature_verified=True,
        payload={
            "type": event.event_type,
            "mode": event.mode,
            "data": event.data,
        },
    )
    db.session.add(row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = WebhookEvent.query.filter_by(
            provider=provider_name, event_id=event.event_id
        ).first()
        if existing is None:
            raise
        return existing, True
    return row, False


def handle_hepaid_webhook(headers, raw_body, provider):
    """Verify, store and process one HePaid request.

    Returns (event_row, result) where result is processed, duplicate or ignored.
    Raises WebhookVerificationError for a bad signature.
    """
    event = provider.handle_webhook(headers, raw_body)

    # A Test deployment must never act on a Live event (or the other way round).
    # The signature can still be valid, because the secret is shared per endpoint.
    expected_mode = getattr(provider, "mode", None)
    if event.mode and expected_mode and event.mode.lower() != expected_mode.lower():
        row, _duplicate = record_event("hepaid", event)
        row.status = "ignored"
        row.error = "Event mode {} does not match key mode {}.".format(
            event.mode, expected_mode
        )
        db.session.commit()
        return row, "ignored"

    row, duplicate = record_event("hepaid", event)

    if duplicate and row.status in ("processed", "ignored"):
        return row, "duplicate"

    row_id = row.id
    row.attempts = (row.attempts or 0) + 1
    db.session.commit()

    try:
        result = _dispatch(event, provider)
    except Exception as exc:
        db.session.rollback()
        row = db.session.get(WebhookEvent, row_id)
        row.status = "failed"
        row.error = str(exc)[:500]
        db.session.commit()
        raise

    row = db.session.get(WebhookEvent, row_id) or row
    row.status = result
    row.error = None
    row.processed_at = utcnow()
    db.session.commit()
    return row, result


def _dispatch(event, provider):
    if event.event_type == "ping":
        return "processed"
    if event.event_type == "virtual_account.credited":
        return _handle_pay_in(event, provider)
    if event.event_type in ("transfer.succeeded", "transfer.failed", "transfer.reversed"):
        return _handle_transfer(event)
    return "ignored"


def _handle_pay_in(event, provider):
    data = event.data or {}
    transaction = data.get("transaction") or {}
    virtual_account = data.get("virtualAccount") or {}

    account = None
    if virtual_account.get("reference"):
        account = CollectionAccount.query.filter_by(
            provider_reference=virtual_account["reference"]
        ).first()
    if account is None and transaction.get("virtualAccountId"):
        account = CollectionAccount.query.filter_by(
            provider_account_id=transaction["virtualAccountId"]
        ).first()
    if account is None:
        return "ignored"

    # The webhook says money arrived; ask the provider to confirm it before
    # crediting anything. A failed provider check raises and the event retries.
    reference = transaction.get("reference") or virtual_account.get("reference")
    if not reference:
        raise ValueError("Pay-in event has no transaction reference.")
    verified = provider.get_transaction(reference)

    if verified.status != "success" or verified.amount_paid <= 0:
        return "ignored"
    if (
        verified.virtual_account_id
        and account.provider_account_id
        and verified.virtual_account_id != account.provider_account_id
    ):
        raise ValueError("Pay-in transaction does not belong to this collection account.")

    user = db.session.get(User, account.user_id)
    amount = int(verified.amount_paid)
    pay_in = PayIn.query.filter_by(provider_reference=reference).first()
    if pay_in is None:
        pay_in = PayIn(
            user_id=user.id,
            provider_reference=reference,
            provider_transaction_id=verified.provider_id or transaction.get("id"),
            amount=amount,
            sender_name=verified.sender_name or (transaction.get("sender") or {}).get("accountName"),
            paid_at=parse_timestamp(verified.paid_at or transaction.get("paidAt")),
        )
        db.session.add(pay_in)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            pay_in = PayIn.query.filter_by(provider_reference=reference).first()
            if pay_in is None:
                raise

    ledger.record_pay_in(
        user.id, reference, pay_in.amount,
        "Salary pay-in from {}".format(pay_in.sender_name or "sender"),
    )
    db.session.commit()

    try:
        execute_split(
            user, provider,
            cycle=pay_in.paid_at.strftime("%Y-%m"),
            trigger="payin",
            base_amount=pay_in.amount,
            pay_in=pay_in,
        )
    except SplitNotAllowed:
        # Money is recorded in the collection account; KYC will be the next step.
        return "processed"
    return "processed"


# The event type is the provider's own classification, so it wins over a
# missing or oddly-worded `status` field inside the payload.
EVENT_STATUS = {
    "transfer.succeeded": "success",
    "transfer.failed": "failed",
    "transfer.reversed": "reversed",
}


def _transfer_status(event, data):
    """Work out the transfer status, trusting the event type over the payload.

    A `transfer.reversed` event is a reversal whatever its `status` field says.
    Relying on the field alone silently drops a reversal when the provider
    omits it or words it differently, leaving a paid row that never gets undone.
    """
    event_type = (event.event_type or "").lower()
    if event_type in EVENT_STATUS:
        return EVENT_STATUS[event_type]
    return normalise_transfer_status(data.get("status"))


def _handle_transfer(event):
    data = event.data or {}
    reference = data.get("reference")
    if not reference:
        return "ignored"

    item = Disbursement.query.filter_by(provider_reference=reference).first()
    if item is None:
        return "ignored"

    status = _transfer_status(event, data)
    failure_reason = data.get("failureReason")
    fee = int(data.get("fee") or 0)
    apply_transfer_status(item.user, item, status, failure_reason, fee)
    return "processed"
