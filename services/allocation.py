"""The allocation engine.

Pure arithmetic: give it rules, the salary amount percentages are based on, and
the money actually available. It returns one decision per active rule in
priority order. It does not touch the database or any provider.
"""

from dataclasses import dataclass

from services.splitting import rule_amount


@dataclass(frozen=True)
class Allocation:
    rule: object
    desired_amount: int  # what the rule asks for, kobo
    amount: int  # what we can actually pay now, kobo
    outcome: str  # full / partial / skipped


def allocate(rules, base_amount, available, desired_overrides=None):
    """Return (allocations, unallocated_kobo).

    Rules run in priority order (lower number first, then id). A rule can take
    at most what is still available. `base_amount` is used for percentages; it
    is normally the salary pay-in, not the expected income. A retry can pass
    `desired_overrides` to keep the amount that failed last time.
    """
    remaining = max(available, 0)
    allocations = []
    overrides = desired_overrides or {}

    for rule in sorted(rules, key=lambda item: (item.priority, item.id)):
        if not rule.active:
            continue

        desired = overrides.get(rule.id, rule_amount(rule, base_amount))
        if desired <= 0:
            amount = 0
            outcome = "skipped"
        else:
            amount = min(desired, remaining)
            if amount <= 0:
                outcome = "skipped"
            elif amount < desired:
                outcome = "partial"
            else:
                outcome = "full"

        remaining -= amount
        allocations.append(
            Allocation(
                rule=rule, desired_amount=desired, amount=amount, outcome=outcome
            )
        )

    return allocations, remaining
