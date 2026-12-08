import uuid
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import db, LedgerEntry
from services import payments
from services.money import naira, plain_naira, parse_decimal


# how many kobo a rule takes out of a given income
def rule_amount(rule, income):
    if rule.split_type == "percent":
        return income * rule.value // 100
    return rule.value


# total kobo taken by all of a user's rules, optionally ignoring one rule (used when editing it)
def total_allocated(user, income, skip_rule_id=None):
    return sum(rule_amount(r, income) for r in user.rules if r.id != skip_rule_id)


# checks the rule form and returns (clean_data, None) or (None, error_message)
def parse_rule_form(user, form, skip_rule_id=None):
    label = form.get("label", "").strip()
    destination_type = form.get("destination_type", "")
    split_type = form.get("split_type", "")
    bank_code = form.get("bank_code", "").strip()
    account_number = form.get("account_number", "").strip()
    raw = parse_decimal(form.get("value", ""))

    if user.monthly_income <= 0:
        return None, "Set your monthly income first."
    if not label:
        return None, "Give the rule a name."
    if destination_type not in ("savings", "external"):
        return None, "Choose where the money goes."
    if split_type not in ("fixed", "percent"):
        return None, "Choose fixed amount or percent."
    if raw is None or raw <= 0:
        return None, "Enter an amount greater than zero."

    if split_type == "percent":
        if raw != int(raw) or not 1 <= raw <= 100:
            return None, "Percent must be a whole number from 1 to 100."
        value = int(raw)
    else:
        if raw * 100 != int(raw * 100):
            return None, "Amount can have at most 2 decimal places."
        value = int(raw * 100)  # naira to kobo

    if destination_type == "external":
        if not bank_code:
            return None, "Enter the recipient's bank code."
        if not (account_number.isdigit() and len(account_number) == 10):
            return None, "Account number must be exactly 10 digits."
    else:
        bank_code = None
        account_number = None

    candidate = value if split_type == "fixed" else user.monthly_income * value // 100
    total = total_allocated(user, user.monthly_income, skip_rule_id) + candidate
    if total > user.monthly_income:
        return None, "Your rules would add up to {} which is more than your income of {}.".format(
            naira(total), naira(user.monthly_income)
        )

    return {
        "label": label,
        "destination_type": destination_type,
        "split_type": split_type,
        "value": value,
        "bank_code": bank_code,
        "account_number": account_number,
    }, None


# turns a saved rule back into form values so the edit page can pre-fill them
def rule_to_form(rule):
    return {
        "label": rule.label,
        "destination_type": rule.destination_type,
        "split_type": rule.split_type,
        "value": plain_naira(rule.value) if rule.split_type == "fixed" else str(rule.value),
        "bank_code": rule.bank_code or "",
        "account_number": rule.account_number or "",
    }


# the pay cycle is just the year and month, e.g. "2026-12"
def current_cycle():
    return datetime.now(timezone.utc).strftime("%Y-%m")


# actually moves one payment and says how it ended: (status, note)
def settle(rule, entry):
    if rule.destination_type == "savings":
        return "completed", None
    try:
        return payments.send_transfer(rule, entry.amount, entry.provider_reference)
    except payments.PaymentError as exc:
        return "failed", str(exc)[:200]
    except payments.PaymentUnknown as exc:
        # we can't tell if the money moved, so it stays pending and is never auto-retried
        return "pending", str(exc)[:200]


# applies every rule once for the given cycle
# returns (payments_completed, kobo_moved, payments_with_problems)
def run_split(user, cycle):
    existing = {
        entry.rule_id: entry
        for entry in LedgerEntry.query.filter_by(user_id=user.id, cycle=cycle)
        if entry.rule_id is not None
    }

    made = 0
    moved = 0
    problems = 0

    for rule in user.rules:
        entry = existing.get(rule.id)

        # completed = done; pending = outcome unknown, so we never pay it again automatically
        if entry is not None and entry.status in ("completed", "pending"):
            continue

        if entry is None:
            amount = rule_amount(rule, user.monthly_income)
            if amount <= 0:
                continue
            entry = LedgerEntry(
                user_id=user.id,
                rule_id=rule.id,
                cycle=cycle,
                label=rule.label,
                destination_type=rule.destination_type,
                account_last4=rule.account_number[-4:] if rule.account_number else None,
                amount=amount,
                status="pending",
                provider_reference=(
                    "paysplit-" + uuid.uuid4().hex[:20]
                    if rule.destination_type == "external"
                    else None
                ),
            )
            db.session.add(entry)
        else:
            # a failed payment from earlier: try again with the same reference
            entry.status = "pending"
            entry.note = None

        # the intention is saved BEFORE any money moves, so a crash can never cause a double payment
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            continue

        status, note = settle(rule, entry)
        entry.status = status
        entry.note = note
        db.session.commit()

        if status == "completed":
            made += 1
            moved += entry.amount
        else:
            problems += 1

    return made, moved, problems


# total kobo this user has moved into savings so far
def savings_balance(user):
    total = db.session.query(func.coalesce(func.sum(LedgerEntry.amount), 0)).filter(
        LedgerEntry.user_id == user.id,
        LedgerEntry.destination_type == "savings",
        LedgerEntry.status == "completed",
    ).scalar()
    return int(total)