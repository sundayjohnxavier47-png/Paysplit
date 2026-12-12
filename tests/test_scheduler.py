from models import Disbursement
from services import ledger
from services.scheduler import run_due_splits


def test_due_splits_run_once_and_only_after_pay_day(
    ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user(pay_day=1)  # day 1 has always arrived
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")

    first = run_due_splits()
    second = run_due_splits()

    assert len(first) == 1
    assert first[0][0] == user.email
    assert second == []
    assert Disbursement.query.count() == 1
    assert ledger.wallet_balance(wallet) == 2_000_000
