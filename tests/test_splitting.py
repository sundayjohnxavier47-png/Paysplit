import pytest

from models import LedgerEntry, Rule, User
from services import payments
from services.scheduler import run_due_splits
from services.splitting import parse_rule_form, rule_amount, run_split

SAVINGS_10_PERCENT = dict(label="Savings", destination_type="savings", split_type="percent", value=10)
MOTHER_100K = dict(
    label="Mother", destination_type="external", split_type="fixed",
    value=10_000_000, bank_code="057", account_number="1000000001",
)


class FakePaystack:
    """Stands in for Paystack so tests never touch the internet."""

    def __init__(self, transfer_result=None):
        self.transfer_calls = 0
        self.transfer_result = transfer_result or {"status": "success"}

    def __call__(self, method, path, payload=None):
        if path == "/transferrecipient":
            return {"recipient_code": "RCP_test"}
        self.transfer_calls += 1
        if isinstance(self.transfer_result, Exception):
            raise self.transfer_result
        return self.transfer_result


def form(**overrides):
    data = {
        "label": "Mother", "destination_type": "external", "split_type": "fixed",
        "value": "100000", "bank_code": "057", "account_number": "1000000001",
    }
    data.update(overrides)
    return data


# ---------- the money maths ----------

def test_rule_amount_percent_and_fixed():
    assert rule_amount(Rule(split_type="percent", value=10), 60_000_000) == 6_000_000
    assert rule_amount(Rule(split_type="fixed", value=10_000_000), 60_000_000) == 10_000_000


# ---------- the split engine ----------

def test_split_pays_every_rule(make_user, monkeypatch):
    monkeypatch.setattr(payments, "_call", FakePaystack())
    user = make_user([SAVINGS_10_PERCENT, MOTHER_100K])

    assert run_split(user, "2026-12") == (2, 6_000_000 + 10_000_000, 0)
    assert LedgerEntry.query.filter_by(status="completed").count() == 2


def test_running_twice_never_pays_twice(make_user, monkeypatch):
    fake = FakePaystack()
    monkeypatch.setattr(payments, "_call", fake)
    user = make_user([SAVINGS_10_PERCENT, MOTHER_100K])

    run_split(user, "2026-12")
    assert run_split(user, "2026-12") == (0, 0, 0)
    assert LedgerEntry.query.count() == 2
    assert fake.transfer_calls == 1


def test_savings_rule_never_calls_paystack(make_user, monkeypatch):
    monkeypatch.setattr(payments, "_call", lambda *a, **k: pytest.fail("Paystack must not be called"))
    user = make_user([SAVINGS_10_PERCENT])

    assert run_split(user, "2026-12") == (1, 6_000_000, 0)


def test_clear_failure_is_recorded_then_retried_on_the_same_row(make_user, monkeypatch):
    fake = FakePaystack(payments.PaymentError("Insufficient balance"))
    monkeypatch.setattr(payments, "_call", fake)
    user = make_user([MOTHER_100K])

    assert run_split(user, "2026-12") == (0, 0, 1)
    entry = LedgerEntry.query.one()
    assert entry.status == "failed"
    assert "Insufficient" in entry.note
    reference = entry.provider_reference

    fake.transfer_result = {"status": "success"}
    assert run_split(user, "2026-12") == (1, 10_000_000, 0)
    entry = LedgerEntry.query.one()
    assert entry.status == "completed"
    assert entry.provider_reference == reference


def test_unknown_outcome_stays_pending_and_is_never_retried(make_user, monkeypatch):
    fake = FakePaystack(payments.PaymentUnknown("No response from Paystack"))
    monkeypatch.setattr(payments, "_call", fake)
    user = make_user([MOTHER_100K])

    assert run_split(user, "2026-12") == (0, 0, 1)
    assert LedgerEntry.query.one().status == "pending"

    # even if Paystack would now say yes, we must not send the money a second time
    fake.transfer_result = {"status": "success"}
    assert run_split(user, "2026-12") == (0, 0, 0)
    assert fake.transfer_calls == 1


def test_due_splits_run_once(make_user, monkeypatch):
    monkeypatch.setattr(payments, "_call", FakePaystack())
    make_user([SAVINGS_10_PERCENT], pay_day=1)  # day 1 has always arrived

    assert len(run_due_splits()) == 1
    assert run_due_splits() == []


# ---------- rule form validation ----------

def test_valid_rule_is_accepted_and_converted_to_kobo():
    data, error = parse_rule_form(User(monthly_income=60_000_000), form())
    assert error is None
    assert data["value"] == 10_000_000


def test_rule_over_income_is_rejected():
    _, error = parse_rule_form(User(monthly_income=10_000_000), form(value="150000"))
    assert "more than your income" in error


@pytest.mark.parametrize("overrides, expected", [
    ({"value": "0"}, "greater than zero"),
    ({"value": "abc"}, "greater than zero"),
    ({"split_type": "percent", "value": "150"}, "Percent"),
    ({"value": "10.555"}, "2 decimal"),
    ({"account_number": "123"}, "10 digits"),
    ({"bank_code": ""}, "bank code"),
    ({"label": " "}, "name"),
])
def test_bad_rule_input_is_rejected(overrides, expected):
    _, error = parse_rule_form(User(monthly_income=60_000_000), form(**overrides))
    assert expected in error