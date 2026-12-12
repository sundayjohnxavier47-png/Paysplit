"""Rule maths and form validation.

Pure functions only: no provider code, no database writes. The split engine in
Phase 2 reuses `rule_amount` for percentage and fixed rules.
"""

from datetime import datetime, timezone

from models import Beneficiary, Rule, Wallet
from services.money import naira, parse_decimal


def rule_amount(rule, base_amount):
    """How many kobo this rule asks for out of `base_amount`.

    Percentages round DOWN to whole kobo. The leftover kobo stays in the
    collection account, which keeps the arithmetic simple and exact.
    """
    if rule.split_type == "percent":
        return base_amount * rule.value // 100
    return rule.value


def allocated_total(user, base_amount, skip_rule_id=None):
    return sum(
        rule_amount(rule, base_amount)
        for rule in user.rules
        if rule.active and rule.id != skip_rule_id
    )


def destination_label(rule):
    if rule.wallet_id:
        return "Savings · " + rule.wallet.name
    if rule.beneficiary_id:
        return "{} · ••••{}".format(
            rule.beneficiary.name, rule.beneficiary.account_number[-4:]
        )
    return "No destination"


def parse_rule_form(user, form, skip_rule_id=None):
    """Return (clean_data, None) or (None, error_message)."""
    destination = form.get("destination", "")
    split_type = form.get("split_type", "")
    raw_value = parse_decimal(form.get("value", ""))
    raw_priority = parse_decimal(form.get("priority", "100"))
    active = form.get("active") in ("on", "1", "true", "yes")

    kind, _, raw_id = destination.partition(":")
    try:
        destination_id = int(raw_id)
    except (TypeError, ValueError):
        destination_id = None

    if user.expected_income <= 0:
        return None, "Set your expected monthly income first."
    if destination_id is None or kind not in ("wallet", "beneficiary"):
        return None, "Choose where the money should go."
    if split_type not in ("fixed", "percent"):
        return None, "Choose fixed amount or percent."
    if raw_value is None or raw_value <= 0:
        return None, "Enter an amount greater than zero."
    if raw_priority is None or raw_priority != int(raw_priority) or not 1 <= raw_priority <= 999:
        return None, "Priority must be a whole number from 1 to 999."

    if split_type == "percent":
        if raw_value != int(raw_value) or not 1 <= raw_value <= 100:
            return None, "Percent must be a whole number from 1 to 100."
        value = int(raw_value)
    else:
        if raw_value * 100 != int(raw_value * 100):
            return None, "Amount can have at most 2 decimal places."
        value = int(raw_value * 100)  # naira to kobo

    wallet = None
    beneficiary = None
    if kind == "wallet":
        wallet = Wallet.query.filter_by(id=destination_id, user_id=user.id).first()
        if wallet is None:
            return None, "That savings wallet does not exist."
        if Rule.query.filter(
            Rule.user_id == user.id, Rule.wallet_id == wallet.id, Rule.id != skip_rule_id
        ).first():
            return None, "That savings wallet already has a rule."
    else:
        beneficiary = Beneficiary.query.filter_by(
            id=destination_id, user_id=user.id
        ).first()
        if beneficiary is None:
            return None, "That beneficiary does not exist."
        if Rule.query.filter(
            Rule.user_id == user.id,
            Rule.beneficiary_id == beneficiary.id,
            Rule.id != skip_rule_id,
        ).first():
            return None, "That beneficiary already has a rule."

    candidate = value if split_type == "fixed" else user.expected_income * value // 100
    total = allocated_total(user, user.expected_income, skip_rule_id) + candidate
    if total > user.expected_income:
        return None, "Your rules would add up to {} which is more than your expected income of {}.".format(
            naira(total), naira(user.expected_income)
        )

    return {
        "wallet_id": wallet.id if wallet else None,
        "beneficiary_id": beneficiary.id if beneficiary else None,
        "split_type": split_type,
        "value": value,
        "priority": int(raw_priority),
        "active": active,
    }, None


def rule_to_form(rule):
    if rule.wallet_id:
        destination = "wallet:{}".format(rule.wallet_id)
    else:
        destination = "beneficiary:{}".format(rule.beneficiary_id)
    return {
        "destination": destination,
        "split_type": rule.split_type,
        "value": (
            "{:.2f}".format(rule.value / 100)
            if rule.split_type == "fixed"
            else str(rule.value)
        ),
        "priority": str(rule.priority),
        "active": rule.active,
    }


def current_cycle():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def next_priority(user):
    highest = max([rule.priority for rule in user.rules], default=90)
    return highest + 10
