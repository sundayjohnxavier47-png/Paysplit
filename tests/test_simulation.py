import pytest

from models import LedgerEntry
from services import payments
from services.splitting import run_split

MOTHER = dict(
    label="Mother", destination_type="external", split_type="fixed",
    value=10_000_000, bank_code="057", account_number="1000000001",
)


def test_simulation_mode_completes_without_calling_paystack(app, make_user, monkeypatch):
    app.config["PAYMENT_MODE"] = "simulate"
    monkeypatch.setattr(payments, "_call", lambda *a, **k: pytest.fail("Paystack must not be called"))
    user = make_user([MOTHER])

    assert run_split(user, "2026-12") == (1, 10_000_000, 0)
    entry = LedgerEntry.query.one()
    assert entry.status == "completed"
    assert "Simulated" in entry.note


def test_paystack_refusal_is_recorded_as_failed(app, make_user, monkeypatch):
    app.config["PAYMENT_MODE"] = "paystack"

    def refuse(method, path, payload=None):
        if path == "/transferrecipient":
            return {"recipient_code": "RCP_test"}
        raise payments.PaymentError("You cannot initiate third party payouts as a starter business")

    monkeypatch.setattr(payments, "_call", refuse)
    user = make_user([MOTHER])

    assert run_split(user, "2026-12") == (0, 0, 1)
    entry = LedgerEntry.query.one()
    assert entry.status == "failed"
    assert "starter business" in entry.note