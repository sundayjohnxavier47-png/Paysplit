"""Run one split: allocate money, save intent, then move it.

The engine here knows only the `PaymentProvider` interface. It never imports
HePaid, so the ledger and allocation logic stay provider-agnostic.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError

from models import Disbursement, SplitRun, db, utcnow
from services import ledger
from services.allocation import allocate
from services.money import naira
from services.notifications import notify
from services.ports import ProviderError, ProviderUnavailable
from services.splitting import current_cycle, rule_amount


class SplitNotAllowed(Exception):
    """The user has not passed KYC or has no active collection account."""


def can_disburse(user):
    return bool(
        user.kyc
        and user.kyc.status == "approved"
        and user.collection_account
        and user.collection_account.status == "active"
    )


@dataclass
class SplitSummary:
    run: SplitRun
    paid: int
    moved: int
    problems: int
    skipped: int
    partial: int = 0
    already_ran: bool = False


def execute_split(
    user, provider, *, cycle=None, trigger="manual", base_amount=None, pay_in=None
):
    """Run (or resume) the split for one user and month.

    Returns a `SplitSummary`. Raises `SplitNotAllowed` when KYC/account gating
    fails. It is safe to call more than once: the database has one run per
    user/month and one payment row per rule/month.
    """
    if not can_disburse(user):
        raise SplitNotAllowed(
            "Identity verification and an active collection account are required."
        )

    # A run with nothing to do must not consume the month. This used to create
    # an empty "completed" run, which then blocked the real split.
    active_rules = [rule for rule in user.rules if rule.active]
    if not active_rules:
        raise SplitNotAllowed(
            "Add at least one active split rule before running the split."
        )

    cycle = cycle or current_cycle()
    available = ledger.collection_balance(user.id)
    base = available if base_amount is None else base_amount
    run = _get_or_create_run(user, cycle, trigger, base)

    if pay_in is not None and pay_in.split_run_id is None:
        pay_in.split_run_id = run.id
        db.session.commit()

    if run.status == "completed":
        previous = Disbursement.query.filter_by(split_run_id=run.id).all()
        moved = [item for item in previous if item.status != "skipped"]
        if moved:
            return _summary(run, already_ran=True)
        # Nothing actually moved: the run was empty, or every rule was skipped
        # for lack of money. Reopen it so the month is not wrongly consumed.
        # Skipped rows have no ledger postings, so they can be rebuilt safely.
        for item in previous:
            db.session.delete(item)
        run.status = "running"
        run.completed_at = None
        db.session.commit()

    existing = {
        item.rule_id: item
        for item in Disbursement.query.filter_by(split_run_id=run.id).all()
    }

    # What still needs doing? Failed transfers are retried; pending external
    # transfers are never retried because their outcome is unknown.
    candidates = []
    overrides = {}
    for rule in active_rules:
        item = existing.get(rule.id)
        if item is None:
            candidates.append(rule)
        elif item.destination_type == "wallet" and item.status in ("failed", "pending"):
            # Internal wallet moves are idempotent, so a resume is safe.
            candidates.append(rule)
            overrides[rule.id] = item.amount
        elif item.status == "failed":
            candidates.append(rule)
            overrides[rule.id] = item.amount
        elif item.status == "pending" and not item.provider_reference:
            # Crashed before the provider was called: safe to try again.
            candidates.append(rule)
            overrides[rule.id] = item.amount
        # `reversed` rows are deliberately NOT candidates: the transfer was
        # paid, then returned. Retrying the same cycle could pay twice, so a
        # reversal is resolved by the user (or the next cycle), never silently.

    allocations, _remainder = allocate(
        candidates, base, ledger.collection_balance(user.id), overrides
    )

    for allocation in allocations:
        rule = allocation.rule
        item = existing.get(rule.id)
        if item is None:
            item = _create_disbursement(user, run, rule, allocation)
        else:
            if allocation.amount <= 0:
                item.failure_reason = "Not enough money in the collection account to retry."
                db.session.commit()
                continue
            item.amount = allocation.amount
            item.outcome = allocation.outcome
            db.session.commit()

        if item.amount > 0:
            _settle(user, run, provider, item)

    _finish_run(run)
    summary = _summary(run)
    if not summary.already_ran:
        _notify_split(user, summary)
    return summary


def _get_or_create_run(user, cycle, trigger, base_amount):
    run = SplitRun.query.filter_by(user_id=user.id, cycle=cycle).first()
    if run is not None:
        return run

    run = SplitRun(
        user_id=user.id, cycle=cycle, trigger=trigger, base_amount=base_amount
    )
    db.session.add(run)
    try:
        db.session.commit()
    except IntegrityError:
        # Another worker created it first; use theirs.
        db.session.rollback()
        run = SplitRun.query.filter_by(user_id=user.id, cycle=cycle).first()
        if run is None:
            raise
    return run


def _create_disbursement(user, run, rule, allocation):
    bank_code = None
    account_number = None
    account_name = None
    last4 = None

    if rule.wallet_id:
        destination_type = "wallet"
        destination_name = rule.wallet.name if rule.wallet else "Savings"
    else:
        destination_type = "beneficiary"
        beneficiary = rule.beneficiary
        destination_name = beneficiary.name if beneficiary else "Beneficiary"
        if beneficiary:
            bank_code = beneficiary.bank_code
            account_number = beneficiary.account_number
            account_name = beneficiary.account_name
            last4 = beneficiary.account_number[-4:]

    item = Disbursement(
        user_id=user.id,
        split_run_id=run.id,
        rule_id=rule.id,
        cycle=run.cycle,
        destination_type=destination_type,
        wallet_id=rule.wallet_id,
        beneficiary_id=rule.beneficiary_id,
        destination_name=destination_name,
        destination_last4=last4,
        destination_bank_code=bank_code,
        destination_account_number=account_number,
        destination_account_name=account_name,
        desired_amount=allocation.desired_amount,
        amount=allocation.amount,
        status="skipped" if allocation.amount <= 0 else "pending",
        outcome=allocation.outcome,
        idempotency_key="disb_" + uuid.uuid4().hex[:24],
        failure_reason=(
            "Not enough money in the collection account." if allocation.amount <= 0 else None
        ),
        completed_at=utcnow() if allocation.amount <= 0 else None,
    )
    db.session.add(item)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        item = Disbursement.query.filter_by(
            user_id=user.id, rule_id=rule.id, cycle=run.cycle
        ).first()
        if item is None:
            raise
    return item


def _settle(user, run, provider, item):
    if item.destination_type == "wallet":
        _settle_wallet(user, run, item)
        return

    # Save the intent BEFORE calling the provider. A unique row per rule/month
    # means a crash can never lead to a second payment.
    item.attempts = (item.attempts or 0) + 1
    attempt = item.attempts
    item.status = "pending"
    item.failure_reason = None
    # A demo provider marks its references, so the UI can label them DEMO.
    prefix = "demo_paysplit" if getattr(provider, "is_demo", False) else "paysplit"
    item.provider_reference = "{}_{}_{}".format(prefix, item.id, attempt)
    item.idempotency_key = "disb_{}_{}".format(item.id, attempt)
    db.session.commit()

    ledger.record_transfer_initiated(
        user.id,
        item.amount,
        _ref(run, item, "init", attempt),
        "Send {} to {}".format(naira(item.amount), item.destination_name),
    )
    db.session.commit()

    try:
        result = provider.transfer(
            reference=item.provider_reference,
            amount=item.amount,
            bank_code=item.destination_bank_code,
            bank_name=item.beneficiary.bank_name if item.beneficiary else "",
            account_number=item.destination_account_number,
            account_name=item.destination_account_name,
            narration="PaySplit: " + item.destination_name,
            idempotency_key=item.idempotency_key,
        )
    except ProviderError as exc:
        # A clear refusal: the money did not move, so put it back.
        apply_transfer_status(user, item, "failed", str(exc)[:300])
    except ProviderUnavailable as exc:
        # Unknown outcome: leave it pending and never auto-retry it.
        item.status = "pending"
        item.failure_reason = str(exc)[:300]
        db.session.commit()
    else:
        apply_transfer_status(user, item, result.status, result.failure_reason, result.fee)


def _settle_wallet(user, run, item):
    ledger.record_wallet_move(
        user.id,
        item.wallet,
        item.amount,
        _ref(run, item, "wallet", 1),
        "Move {} to {}".format(naira(item.amount), item.destination_name),
    )
    item.attempts = (item.attempts or 0) + 1
    item.status = "success"
    item.completed_at = utcnow()
    item.failure_reason = None
    db.session.commit()


def apply_transfer_status(user, item, status, failure_reason=None, fee=0):
    """Apply a provider outcome to a disbursement and the ledger, once."""
    # A reversal is a movement of its own: the money left, then came back.
    # Handle it before the "already final" guard so it is never swallowed.
    if status == "reversed":
        _apply_reversal(user, item, failure_reason)
        return

    if item.status in ("success", "failed", "reversed"):
        return

    run = item.split_run
    attempt = item.attempts or 1
    reason = (failure_reason or "")[:300] or None

    if status == "success":
        ledger.record_transfer_success(
            user.id,
            item.amount,
            _ref(run, item, "success", attempt),
            "Transfer {} to {}".format(naira(item.amount), item.destination_name),
        )
        item.status = "success"
        item.completed_at = utcnow()
        item.failure_reason = None
    elif status == "failed":
        ledger.record_transfer_failure(
            user.id,
            item.amount,
            _ref(run, item, "failure", attempt),
            "Transfer failed: {}".format(reason or "provider refused"),
        )
        item.status = "failed"
        item.completed_at = utcnow()
        item.failure_reason = reason or "The provider refused the transfer."
    else:
        item.status = "retrying" if status == "retrying" else "pending"
        item.failure_reason = reason

    if fee and status in ("success", "failed"):
        ledger.record_provider_fee(
            user.id,
            fee,
            _ref(run, item, "fee", attempt),
            "Provider fee for {}".format(item.destination_name),
        )

    db.session.commit()
    if run is not None:
        _finish_run(run)

    if status in ("failed", "retrying"):
        title = "Transfer failed" if status == "failed" else "Transfer is retrying"
        body = "{} to {}. {}".format(
            naira(item.amount),
            item.destination_name,
            reason or "The provider has not confirmed the transfer yet.",
        )
        notify(
            item.user,
            "transfer_" + status,
            title,
            body,
            link="/history",
            email=True,
            dedupe_key="transfer:{}:{}:{}".format(item.id, status, attempt),
        )


def _apply_reversal(user, item, failure_reason=None):
    """Undo a previously successful transfer that the bank sent back.

    Only a `success` row can be reversed: a row that never moved money has
    nothing to undo. The reversal posts once; a repeat webhook is a no-op.
    """
    if item.status == "reversed":
        return
    if item.status != "success":
        # Never paid, so there is nothing to reverse. Leave the row alone.
        return

    run = item.split_run
    attempt = item.attempts or 1
    reason = (failure_reason or "")[:300] or None

    ledger.record_transfer_reversal(
        user.id,
        item.amount,
        _ref(run, item, "reversal", attempt),
        "Transfer reversed: {} to {}".format(naira(item.amount), item.destination_name),
    )
    item.status = "reversed"
    item.failure_reason = reason or "The receiving bank returned the money."
    db.session.commit()

    if run is not None:
        _finish_run(run)

    notify(
        item.user,
        "transfer_reversed",
        "Transfer reversed",
        "{} to {} came back and was returned to your collection account. {}".format(
            naira(item.amount), item.destination_name, reason or ""
        ).strip(),
        link="/history",
        email=True,
        dedupe_key="transfer:{}:reversed".format(item.id),
    )


def _notify_split(user, summary):
    run = summary.run
    if run.status == "completed":
        title = "Split completed"
    elif run.status == "failed":
        title = "Split failed"
    else:
        title = "Split partly completed"

    body = "{} payment(s) totalling {} for {}.".format(
        summary.paid, naira(summary.moved), run.cycle
    )
    if summary.skipped:
        body += " {} rule(s) were skipped.".format(summary.skipped)
    if summary.partial:
        body += " {} rule(s) were only partly paid.".format(summary.partial)
    if summary.problems:
        body += " {} payment(s) need attention.".format(summary.problems)

    notify(
        user,
        "split_executed",
        title,
        body,
        link="/history",
        email=True,
        dedupe_key="split:{}".format(run.id),
    )
    if summary.skipped or summary.partial:
        notify(
            user,
            "insufficient_funds",
            "Some rules were not fully paid",
            "There was not enough money in the collection account to pay every rule in full. "
            + body,
            link="/history",
            email=True,
            dedupe_key="split:{}:insufficient".format(run.id),
        )


def _ref(run, item, kind, attempt):
    return "split:{}:{}:{}:{}".format(run.id, kind, item.id, attempt)


def _finish_run(run):
    items = Disbursement.query.filter_by(split_run_id=run.id).all()
    statuses = [item.status for item in items]
    outcomes = [item.outcome for item in items]

    if any(status in ("pending", "retrying") for status in statuses):
        run.status = "partial"
        run.completed_at = None
    elif any(status == "failed" for status in statuses):
        run.status = "failed" if "success" not in statuses else "partial"
        run.completed_at = utcnow()
    elif any(status == "reversed" for status in statuses):
        # A payment that came back leaves the cycle needing attention.
        run.status = "partial"
        run.completed_at = utcnow()
    elif any(outcome in ("partial", "skipped") for outcome in outcomes):
        run.status = "partial"
        run.completed_at = utcnow()
    else:
        run.status = "completed"
        run.completed_at = utcnow()
    db.session.commit()


def _summary(run, already_ran=False):
    items = Disbursement.query.filter_by(split_run_id=run.id).all()
    return SplitSummary(
        run=run,
        paid=sum(1 for item in items if item.status == "success"),
        moved=sum(item.amount for item in items if item.status == "success"),
        problems=sum(
            1 for item in items if item.status in ("failed", "pending", "retrying", "reversed")
        ),
        skipped=sum(1 for item in items if item.status == "skipped"),
        partial=sum(1 for item in items if item.outcome == "partial"),
        already_ran=already_ran,
    )
