from models import Notification
from services import ledger
from services.execution import execute_split
from services.notifications import notify, unread_count
from services.ports import ProviderError


def test_notification_is_in_app_and_email(client, make_user, fake_mailer):
    user = make_user()

    row = notify(
        user, "test_kind", "Test title", "Test body",
        link="/history", email=True, dedupe_key="test:1",
    )

    assert row.id is not None
    assert row.email_status == "sent"
    assert unread_count(user.id) == 1
    assert len(fake_mailer.sent) == 1
    assert fake_mailer.sent[0]["to"] == user.email
    assert "Test body" in fake_mailer.sent[0]["body"]
    assert "/history" in fake_mailer.sent[0]["body"]


def test_duplicate_dedupe_key_is_not_sent_twice(make_user, fake_mailer):
    user = make_user()

    notify(user, "test_kind", "Title", "Body", email=True, dedupe_key="same")
    notify(user, "test_kind", "Title", "Body", email=True, dedupe_key="same")

    assert Notification.query.count() == 1
    assert len(fake_mailer.sent) == 1


def test_unverified_user_gets_in_app_only(make_user, fake_mailer):
    user = make_user(verified=False)

    row = notify(user, "test_kind", "Title", "Body", email=True)

    assert row.email_status is None
    assert fake_mailer.sent == []


def test_login_creates_a_notification(client, make_user, fake_mailer):
    user = make_user()

    client.post(
        "/login", data={"email": user.email, "password": "longenough1"}
    )

    row = Notification.query.filter_by(user_id=user.id, kind="login").one()
    assert row.read_at is None
    assert len(fake_mailer.sent) == 1


def test_notifications_page_and_mark_read(client, make_user):
    user = make_user()
    notify(user, "one", "First", "Body one")
    notify(user, "two", "Second", "Body two")
    client.post("/login", data={"email": user.email, "password": "longenough1"})

    page = client.get("/notifications")
    assert b"First" in page.data
    assert b"Second" in page.data

    client.post("/notifications/read")
    assert Notification.query.filter_by(user_id=user.id, read_at=None).count() == 0


def test_split_notification_is_created_once(
    ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")

    execute_split(user, fake_provider, cycle="2026-12")
    execute_split(user, fake_provider, cycle="2026-12")

    rows = Notification.query.filter_by(user_id=user.id, kind="split_executed").all()
    assert len(rows) == 1


def test_failed_transfer_creates_a_notification(
    ready_user, make_beneficiary, make_rule, fake_provider
):
    user = ready_user()
    make_rule(user, beneficiary=make_beneficiary(user), value=3_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    fake_provider.transfer_error = ProviderError("Insufficient balance")

    execute_split(user, fake_provider, cycle="2026-12")

    rows = Notification.query.filter_by(user_id=user.id, kind="transfer_failed").all()
    assert len(rows) == 1
