import pytest

from models import Rule, db
from services.splitting import (
    allocated_total,
    parse_rule_form,
    rule_amount,
    rule_to_form,
)


def form(destination, **overrides):
    data = {
        "destination": destination,
        "split_type": "fixed",
        "value": "1000",
        "priority": "10",
        "active": "on",
    }
    data.update(overrides)
    return data


def test_rule_amount_percent_rounds_down_and_fixed_is_exact():
    assert rule_amount(Rule(split_type="percent", value=10), 60_000_000) == 6_000_000
    assert rule_amount(Rule(split_type="percent", value=33), 1001) == 330
    assert rule_amount(Rule(split_type="fixed", value=10_000_000), 60_000_000) == 10_000_000


def test_valid_fixed_rule_is_converted_to_kobo(make_user, make_wallet):
    user = make_user(income=60_000_000)
    wallet = make_wallet(user)

    data, error = parse_rule_form(user, form("wallet:{}".format(wallet.id), value="100000"))

    assert error is None
    assert data == {
        "wallet_id": wallet.id,
        "beneficiary_id": None,
        "split_type": "fixed",
        "value": 10_000_000,
        "priority": 10,
        "active": True,
    }


def test_rule_over_expected_income_is_rejected(make_user, make_wallet):
    user = make_user(income=10_000_000)
    wallet = make_wallet(user)

    _, error = parse_rule_form(
        user, form("wallet:{}".format(wallet.id), value="150000")
    )

    assert "more than your expected income" in error


def test_percent_rules_count_towards_the_same_limit(make_user, make_wallet):
    user = make_user(income=10_000_000)
    first = make_wallet(user, name="Rent")
    second = make_wallet(user, name="Food")

    db.session.add(
        Rule(user_id=user.id, wallet_id=first.id, split_type="percent", value=70, priority=1)
    )
    db.session.commit()

    _, error = parse_rule_form(
        user, form("wallet:{}".format(second.id), split_type="percent", value="40")
    )

    assert "more than your expected income" in error


def test_one_rule_per_wallet(make_user, make_wallet):
    user = make_user()
    wallet = make_wallet(user)

    db.session.add(
        Rule(user_id=user.id, wallet_id=wallet.id, split_type="fixed", value=1000)
    )
    db.session.commit()

    _, error = parse_rule_form(user, form("wallet:{}".format(wallet.id)))

    assert "already has a rule" in error


def test_paused_rules_do_not_count_towards_allocation(make_user, make_wallet):
    user = make_user(income=10_000_000)
    wallet = make_wallet(user)

    db.session.add(
        Rule(
            user_id=user.id, wallet_id=wallet.id, split_type="fixed",
            value=9_000_000, active=False,
        )
    )
    db.session.commit()

    assert allocated_total(user, user.expected_income) == 0


@pytest.mark.parametrize(
    "overrides, expected",
    [
        ({"value": "0"}, "greater than zero"),
        ({"value": "abc"}, "greater than zero"),
        ({"split_type": "percent", "value": "150"}, "Percent"),
        ({"value": "10.555"}, "2 decimal"),
        ({"priority": "0"}, "Priority"),
        ({"priority": "1.5"}, "Priority"),
    ],
)
def test_bad_rule_input_is_rejected(make_user, make_wallet, overrides, expected):
    user = make_user()
    wallet = make_wallet(user)

    _, error = parse_rule_form(user, form("wallet:{}".format(wallet.id), **overrides))

    assert expected in error


def test_unknown_destination_is_rejected(make_user):
    user = make_user()

    _, error = parse_rule_form(user, form("wallet:999"))

    assert "does not exist" in error


def test_rule_to_form_round_trips(make_user, make_wallet):
    user = make_user()
    wallet = make_wallet(user)
    rule = Rule(
        user_id=user.id, wallet_id=wallet.id, split_type="fixed",
        value=12_500_000, priority=30, active=False,
    )

    values = rule_to_form(rule)

    assert values["destination"] == "wallet:{}".format(wallet.id)
    assert values["value"] == "125000.00"
    assert values["priority"] == "30"
    assert values["active"] is False
