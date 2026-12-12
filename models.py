"""Database models for PaySplit.

Money is always an integer number of kobo (NGN 1.00 = 100 kobo).
The ledger tables record every movement twice: once as a debit and once as a
credit, so the books can never be out of balance.
"""

from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint, event

db = SQLAlchemy()


def utcnow():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120), nullable=False, default="")
    # Used only to preview and validate rules. Actual money comes from pay-ins.
    expected_income = db.Column(db.BigInteger, nullable=False, default=0)
    pay_day = db.Column(db.Integer, nullable=False, default=25)
    email_verified_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    kyc = db.relationship(
        "KycRecord", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    collection_account = db.relationship(
        "CollectionAccount", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    wallets = db.relationship(
        "Wallet", back_populates="user", cascade="all, delete-orphan", order_by="Wallet.name"
    )
    beneficiaries = db.relationship(
        "Beneficiary",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="Beneficiary.name",
    )
    rules = db.relationship(
        "Rule", back_populates="user", cascade="all, delete-orphan", order_by="Rule.priority"
    )
    split_runs = db.relationship("SplitRun", back_populates="user", cascade="all, delete-orphan")
    pay_ins = db.relationship("PayIn", back_populates="user", cascade="all, delete-orphan")
    notifications = db.relationship(
        "Notification", back_populates="user", cascade="all, delete-orphan"
    )


class Wallet(db.Model):
    """A savings pot owned by the user. Its balance is derived from the ledger."""

    __tablename__ = "wallets"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    target_amount = db.Column(db.BigInteger)  # optional, kobo
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="wallets")
    rules = db.relationship("Rule", back_populates="wallet")

    __table_args__ = (db.UniqueConstraint("user_id", "name", name="wallet_name_per_user"),)


class Beneficiary(db.Model):
    """A bank account that must be name-checked with the provider before saving."""

    __tablename__ = "beneficiaries"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)  # the user's label, e.g. "Mother"
    bank_code = db.Column(db.String(20), nullable=False)
    bank_name = db.Column(db.String(100), nullable=False, default="")
    account_number = db.Column(db.String(10), nullable=False)
    account_name = db.Column(db.String(200), nullable=False)  # returned by name enquiry
    verified_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="beneficiaries")
    rules = db.relationship("Rule", back_populates="beneficiary")

    __table_args__ = (
        db.UniqueConstraint(
            "user_id", "bank_code", "account_number", name="beneficiary_account_per_user"
        ),
    )


class Rule(db.Model):
    """ONE destination. Either a savings wallet or a bank beneficiary, never both."""

    __tablename__ = "rules"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    wallet_id = db.Column(db.Integer, db.ForeignKey("wallets.id"))
    beneficiary_id = db.Column(db.Integer, db.ForeignKey("beneficiaries.id"))
    split_type = db.Column(db.String(10), nullable=False)  # "fixed" or "percent"
    value = db.Column(db.BigInteger, nullable=False)  # kobo if fixed, whole percent if percent
    priority = db.Column(db.Integer, nullable=False, default=100)  # lower runs first
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="rules")
    wallet = db.relationship("Wallet", back_populates="rules")
    beneficiary = db.relationship("Beneficiary", back_populates="rules")
    disbursements = db.relationship("Disbursement", back_populates="rule")

    __table_args__ = (
        CheckConstraint(
            "(wallet_id IS NOT NULL AND beneficiary_id IS NULL) OR "
            "(wallet_id IS NULL AND beneficiary_id IS NOT NULL)",
            name="rule_exactly_one_destination",
        ),
        # One rule per destination, enforced by the database as well as the form.
        db.UniqueConstraint("user_id", "wallet_id", name="one_rule_per_wallet"),
        db.UniqueConstraint("user_id", "beneficiary_id", name="one_rule_per_beneficiary"),
    )


class KycRecord(db.Model):
    """KYC status only. Full BVN/NIN values are passed to the provider and never stored."""

    __tablename__ = "kyc_records"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    id_type = db.Column(db.String(10), nullable=False)  # "bvn" or "nin"
    id_last4 = db.Column(db.String(4), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")  # pending/in_review/approved/rejected
    liveness_status = db.Column(db.String(20), nullable=False, default="pending")
    provider_reference = db.Column(db.String(120))
    rejection_reason = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="kyc")


class CollectionAccount(db.Model):
    """The user's dedicated HePaid virtual account. Salaries are paid in here."""

    __tablename__ = "collection_accounts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    provider_reference = db.Column(db.String(100), unique=True, nullable=False)
    provider_account_id = db.Column(db.String(100))
    status = db.Column(db.String(20), nullable=False, default="pending")  # pending/active/failed
    account_name = db.Column(db.String(100), nullable=False, default="")
    bank_name = db.Column(db.String(100), nullable=False, default="")
    bank_code = db.Column(db.String(20), nullable=False, default="")
    account_number = db.Column(db.String(20), nullable=False, default="")
    failure_reason = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="collection_account")


class PayIn(db.Model):
    """One confirmed salary credit into a collection account."""

    __tablename__ = "pay_ins"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    provider_reference = db.Column(db.String(120), unique=True, nullable=False)
    provider_transaction_id = db.Column(db.String(120), unique=True)
    amount = db.Column(db.BigInteger, nullable=False)
    sender_name = db.Column(db.String(200))
    paid_at = db.Column(db.DateTime)
    split_run_id = db.Column(db.Integer, db.ForeignKey("split_runs.id"))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="pay_ins")
    split_run = db.relationship("SplitRun", back_populates="pay_ins")


class SplitRun(db.Model):
    """One split attempt for one month. The unique constraint is the double-run guard."""

    __tablename__ = "split_runs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    cycle = db.Column(db.String(7), nullable=False)  # "2026-12"
    trigger = db.Column(db.String(20), nullable=False)  # payin/scheduled/manual
    base_amount = db.Column(db.BigInteger, nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default="running")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    completed_at = db.Column(db.DateTime)

    user = db.relationship("User", back_populates="split_runs")
    pay_ins = db.relationship("PayIn", back_populates="split_run")
    disbursements = db.relationship("Disbursement", back_populates="split_run")

    __table_args__ = (
        db.UniqueConstraint("user_id", "cycle", name="one_split_run_per_cycle"),
    )


class Disbursement(db.Model):
    """One rule's payment in one cycle. Saved as pending BEFORE any money moves."""

    __tablename__ = "disbursements"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    split_run_id = db.Column(db.Integer, db.ForeignKey("split_runs.id"), nullable=False)
    rule_id = db.Column(db.Integer, db.ForeignKey("rules.id"))  # null if the rule was deleted
    cycle = db.Column(db.String(7), nullable=False)
    destination_type = db.Column(db.String(20), nullable=False)  # wallet/beneficiary
    wallet_id = db.Column(db.Integer, db.ForeignKey("wallets.id"))
    beneficiary_id = db.Column(db.Integer, db.ForeignKey("beneficiaries.id"))
    # Snapshot of the destination at payment time, so history survives edits/deletes.
    destination_name = db.Column(db.String(200), nullable=False)
    destination_last4 = db.Column(db.String(4))
    destination_bank_code = db.Column(db.String(20))
    destination_account_number = db.Column(db.String(10))
    destination_account_name = db.Column(db.String(200))
    desired_amount = db.Column(db.BigInteger, nullable=False)
    amount = db.Column(db.BigInteger, nullable=False)
    # Transfer lifecycle: pending/success/failed/retrying/skipped.
    status = db.Column(db.String(20), nullable=False, default="pending")
    # Allocation result: full/partial/skipped.
    outcome = db.Column(db.String(20), nullable=False, default="full")
    provider_reference = db.Column(db.String(120), unique=True)
    idempotency_key = db.Column(db.String(120), unique=True, nullable=False)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    failure_reason = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    completed_at = db.Column(db.DateTime)

    split_run = db.relationship("SplitRun", back_populates="disbursements")
    rule = db.relationship("Rule", back_populates="disbursements")
    user = db.relationship("User")
    wallet = db.relationship("Wallet")
    beneficiary = db.relationship("Beneficiary")

    __table_args__ = (
        # A rule can only be paid once per month, whatever triggers the split.
        db.UniqueConstraint("user_id", "rule_id", "cycle", name="one_payment_per_rule_per_cycle"),
    )


class LedgerAccount(db.Model):
    """A named pot in the books. Asset/expense balances rise with debits."""

    __tablename__ = "ledger_accounts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    wallet_id = db.Column(db.Integer, db.ForeignKey("wallets.id"))
    code = db.Column(db.String(120), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    account_type = db.Column(db.String(20), nullable=False)  # asset/expense/income/liability/equity
    currency = db.Column(db.String(3), nullable=False, default="NGN")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class LedgerTransaction(db.Model):
    """A balanced group of ledger entries. Its reference makes posting idempotent."""

    __tablename__ = "ledger_transactions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    kind = db.Column(db.String(40), nullable=False)
    reference = db.Column(db.String(160), unique=True, nullable=False)
    description = db.Column(db.String(300), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    entries = db.relationship("LedgerEntry", back_populates="transaction")


class LedgerEntry(db.Model):
    """One side of one movement. Entries are never updated or deleted."""

    __tablename__ = "ledger_entries"

    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(
        db.Integer, db.ForeignKey("ledger_transactions.id"), nullable=False
    )
    account_id = db.Column(db.Integer, db.ForeignKey("ledger_accounts.id"), nullable=False)
    direction = db.Column(db.String(6), nullable=False)  # debit/credit
    amount = db.Column(db.BigInteger, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    transaction = db.relationship("LedgerTransaction", back_populates="entries")
    account = db.relationship("LedgerAccount")

    __table_args__ = (
        CheckConstraint("amount > 0", name="ledger_entry_positive"),
        CheckConstraint("direction IN ('debit', 'credit')", name="ledger_entry_direction"),
    )


@event.listens_for(LedgerEntry, "before_update")
def _ledger_entries_are_immutable(_mapper, _connection, _target):
    raise ValueError("Ledger entries are immutable")


@event.listens_for(LedgerEntry, "before_delete")
def _ledger_entries_cannot_be_deleted(_mapper, _connection, _target):
    raise ValueError("Ledger entries are immutable")


class WebhookEvent(db.Model):
    """Every provider webhook we receive. The unique event id makes retries safe."""

    __tablename__ = "webhook_events"

    id = db.Column(db.Integer, primary_key=True)
    provider = db.Column(db.String(40), nullable=False)
    event_id = db.Column(db.String(120), nullable=False)
    event_type = db.Column(db.String(80), nullable=False)
    signature_verified = db.Column(db.Boolean, nullable=False, default=False)
    payload = db.Column(db.JSON)
    status = db.Column(db.String(20), nullable=False, default="received")
    attempts = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.String(500))
    received_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    processed_at = db.Column(db.DateTime)

    __table_args__ = (
        db.UniqueConstraint("provider", "event_id", name="one_webhook_event_per_provider"),
    )


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    kind = db.Column(db.String(50), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    body = db.Column(db.Text, nullable=False, default="")
    channel = db.Column(db.String(20), nullable=False, default="in_app")  # in_app/email
    link = db.Column(db.String(300))
    # Stops the same split/transfer event creating duplicate notifications.
    dedupe_key = db.Column(db.String(120))
    read_at = db.Column(db.DateTime)
    sent_at = db.Column(db.DateTime)
    email_status = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="notifications")

    __table_args__ = (
        db.UniqueConstraint("user_id", "dedupe_key", name="one_notification_per_key"),
    )


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(80), nullable=False)
    entity_type = db.Column(db.String(40))
    entity_id = db.Column(db.Integer)
    detail = db.Column(db.String(500))
    ip = db.Column(db.String(64))
    user_agent = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class EmailToken(db.Model):
    """One-time links for email verification and password reset. Only a hash is stored."""

    __tablename__ = "email_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    purpose = db.Column(db.String(20), nullable=False)  # verify_email/reset_password
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
