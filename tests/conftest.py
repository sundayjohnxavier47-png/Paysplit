import os

# Must be set BEFORE the app is imported, so tests use a throwaway database,
# fake provider values and no background timer.
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SCHEDULER_ENABLED"] = "0"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["CRON_TOKEN"] = "test-cron-token"
os.environ["HEPAID_SECRET_KEY"] = "hp_test_sk_fake"
os.environ["HEPAID_BASE_URL"] = "https://hepaid.test/v1"
os.environ["HEPAID_WEBHOOK_SECRET"] = "whsec_test"

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from models import (
    Beneficiary,
    CollectionAccount,
    KycRecord,
    Rule,
    User,
    Wallet,
    db,
    utcnow,
)
from services.ports import (
    Bank,
    CollectionAccountResult,
    KycStartResult,
    KycStatusResult,
    PaymentProvider,
    ProviderEvent,
    ResolvedAccount,
    TransactionResult,
    TransferResult,
    VerificationProvider,
    WebhookVerificationError,
)


class FakePaymentProvider(PaymentProvider):
    """A provider double used ONLY in tests. Never part of the application."""

    mode = "Test"

    def __init__(self):
        self.banks = [Bank(code="058", name="GTBank")]
        self.resolved = ResolvedAccount(
            bank_code="058", bank_name="GTBank",
            account_number="0123456789", account_name="ADA OBI",
        )
        self.transfer_calls = []
        self.transfer_result = TransferResult(
            provider_reference="trf_1", provider_id="id_1", status="success",
            amount=0, fee=0,
        )
        self.transfer_error = None
        self.bank_error = None
        self.transaction_result = TransactionResult(
            provider_reference="va_tx_1",
            provider_id="txn_1",
            status="success",
            amount=10_000_000,
            amount_paid=10_000_000,
            currency="NGN",
            virtual_account_id="va_id",
            sender_name="BOLA ADE",
            paid_at="2026-12-01T09:00:00+00:00",
        )
        self.webhook_event = ProviderEvent(
            event_id="evt_1", event_type="ping", data={}, mode="Test"
        )

    def create_collection_account(
        self, *, reference, customer_email, customer_name, external_id,
        identity_type, identity_number,
    ):
        return CollectionAccountResult(
            provider_reference=reference,
            provider_id="va_1",
            status="active",
            account_name=customer_name,
        )

    def transfer(
        self, *, reference, amount, bank_code, bank_name, account_number,
        account_name, narration, idempotency_key,
    ):
        self.transfer_calls.append(
            dict(
                reference=reference, amount=amount, bank_code=bank_code,
                account_number=account_number, account_name=account_name,
                idempotency_key=idempotency_key,
            )
        )
        if self.transfer_error:
            raise self.transfer_error
        if getattr(self, "transfer_results", None):
            return self.transfer_results.pop(0)
        return self.transfer_result

    def resolve_account(self, *, bank_code, account_number):
        return self.resolved

    def list_banks(self):
        if self.bank_error:
            raise self.bank_error
        return self.banks

    def handle_webhook(self, headers, raw_body):
        return self.webhook_event

    def get_transfer(self, reference):
        return self.transfer_result

    def get_transaction(self, reference):
        return self.transaction_result

    def get_collection_account(self, reference):
        return CollectionAccountResult(
            provider_reference=reference, provider_id="va_1", status="active",
            account_name="Ada Obi",
        )


class FakeVerificationProvider(VerificationProvider):
    """A Dojah double used ONLY in tests."""

    def __init__(self):
        self.result = KycStartResult(
            reference="dojah_ref", status="approved",
            message="Identity and selfie match.",
        )
        self.start_calls = []
        self.error = None

    def start_kyc(self, *, id_type, id_number, selfie_image=None, callback_url=None):
        self.start_calls.append(
            {"id_type": id_type, "id_number": id_number, "selfie": selfie_image}
        )
        if self.error:
            raise self.error
        return self.result

    def get_status(self, reference):
        return KycStatusResult(reference=reference, status="approved")

    def handle_webhook(self, headers, raw_body):
        raise WebhookVerificationError("not used in tests")


class FakeMailer:
    """Captures emails so tests can read the one-time link."""

    def __init__(self):
        self.sent = []

    def send(self, to, subject, body):
        self.sent.append({"to": to, "subject": subject, "body": body})


@pytest.fixture
def app():
    app = create_app()
    app.config["TESTING"] = True
    # Most tests post forms without a token; security tests switch this back on.
    app.config["WTF_CSRF_ENABLED"] = False
    with app.app_context():
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def fake_provider(app):
    provider = FakePaymentProvider()
    app.extensions["payment_provider"] = provider
    return provider


@pytest.fixture
def fake_verification(app):
    provider = FakeVerificationProvider()
    app.extensions["verification_provider"] = provider
    return provider


@pytest.fixture
def fake_mailer(app):
    mailer = FakeMailer()
    app.extensions["mailer"] = mailer
    return mailer


@pytest.fixture
def make_user(app):
    def _make(
        email="t@t.com", password="longenough1", income=60_000_000,
        pay_day=25, full_name="Ada Obi", verified=True,
    ):
        user = User(
            email=email,
            password_hash=generate_password_hash(password),
            expected_income=income,
            pay_day=pay_day,
            full_name=full_name,
            email_verified_at=utcnow() if verified else None,
        )
        db.session.add(user)
        db.session.commit()
        return user

    return _make


@pytest.fixture
def make_wallet(app):
    def _make(user, name="Rent", target=None):
        wallet = Wallet(user_id=user.id, name=name, target_amount=target)
        db.session.add(wallet)
        db.session.commit()
        return wallet

    return _make


@pytest.fixture
def make_beneficiary(app):
    def _make(
        user, name="Mother", bank_code="058", bank_name="GTBank",
        account_number="0123456789", account_name="ADA OBI",
    ):
        beneficiary = Beneficiary(
            user_id=user.id,
            name=name,
            bank_code=bank_code,
            bank_name=bank_name,
            account_number=account_number,
            account_name=account_name,
        )
        db.session.add(beneficiary)
        db.session.commit()
        return beneficiary

    return _make


@pytest.fixture
def make_rule(app):
    def _make(
        user, wallet=None, beneficiary=None, split_type="fixed",
        value=5_000_000, priority=10, active=True,
    ):
        rule = Rule(
            user_id=user.id,
            wallet_id=wallet.id if wallet else None,
            beneficiary_id=beneficiary.id if beneficiary else None,
            split_type=split_type,
            value=value,
            priority=priority,
            active=active,
        )
        db.session.add(rule)
        db.session.commit()
        return rule

    return _make


@pytest.fixture
def approve_kyc(app):
    def _make(user, status="approved"):
        record = KycRecord(
            user_id=user.id,
            id_type="bvn",
            id_last4="2222",
            status=status,
            liveness_status=status,
        )
        db.session.add(record)
        db.session.commit()
        return record

    return _make


@pytest.fixture
def make_collection_account(app):
    def _make(
        user, status="active", reference=None, provider_id="va_id",
        account_number="6254727989",
    ):
        account = CollectionAccount(
            user_id=user.id,
            provider_reference=reference or "va_user_{}".format(user.id),
            provider_account_id=provider_id,
            status=status,
            account_name="Ada Obi",
            bank_name="Moniepoint",
            bank_code="50515",
            account_number=account_number,
        )
        db.session.add(account)
        db.session.commit()
        return account

    return _make


@pytest.fixture
def ready_user(make_user, approve_kyc, make_collection_account):
    """A user who passed KYC and has an active collection account."""

    def _make(**kwargs):
        user = make_user(**kwargs)
        approve_kyc(user)
        make_collection_account(user)
        return user

    return _make
