from models import Rule
from services.allocation import allocate


def rule(rule_id, priority, split_type="fixed", value=1_000_000, active=True):
    return Rule(
        id=rule_id, priority=priority, split_type=split_type,
        value=value, active=active,
    )


def test_rules_run_in_priority_order_and_remainder_stays():
    rules = [rule(1, 20, value=4_000_000), rule(2, 10, value=4_000_000)]

    allocations, remainder = allocate(rules, 10_000_000, 10_000_000)

    assert [item.rule.id for item in allocations] == [2, 1]
    assert [item.amount for item in allocations] == [4_000_000, 4_000_000]
    assert remainder == 2_000_000


def test_percentages_round_down_to_whole_kobo():
    allocations, remainder = allocate(
        [rule(1, 10, split_type="percent", value=33)], 1001, 1001
    )

    assert allocations[0].desired_amount == 330
    assert allocations[0].amount == 330
    assert remainder == 671


def test_insufficient_money_is_partial_then_skipped():
    rules = [
        rule(1, 10, value=4_000_000),
        rule(2, 20, value=3_000_000),
        rule(3, 30, value=2_000_000),
    ]

    allocations, remainder = allocate(rules, 10_000_000, 5_000_000)

    assert [item.outcome for item in allocations] == ["full", "partial", "skipped"]
    assert [item.amount for item in allocations] == [4_000_000, 1_000_000, 0]
    assert remainder == 0


def test_paused_rules_are_not_allocated():
    rules = [rule(1, 10, value=1_000_000), rule(2, 20, value=1_000_000, active=False)]

    allocations, remainder = allocate(rules, 10_000_000, 10_000_000)

    assert [item.rule.id for item in allocations] == [1]
    assert remainder == 9_000_000


def test_retry_can_override_the_desired_amount():
    rules = [rule(1, 10, value=5_000_000)]

    allocations, remainder = allocate(
        rules, 10_000_000, 3_000_000, desired_overrides={1: 5_000_000}
    )

    assert allocations[0].desired_amount == 5_000_000
    assert allocations[0].amount == 3_000_000
    assert allocations[0].outcome == "partial"
    assert remainder == 0
