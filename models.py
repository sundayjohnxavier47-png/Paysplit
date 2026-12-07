from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def utcnow():
    return datetime.now(timezone.utc)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    # all money is stored in kobo (whole numbers) to avoid decimal errors
    monthly_income = db.Column(db.Integer, nullable=False, default=0)
    pay_day = db.Column(db.Integer, nullable=False, default=25)  # day of month
    rules = db.relationship("Rule", backref="user", cascade="all, delete-orphan")


class Rule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    label = db.Column(db.String(80), nullable=False)  # e.g. "Mother"
    destination_type = db.Column(db.String(20), nullable=False)  # "savings" or "external"
    split_type = db.Column(db.String(10), nullable=False)  # "fixed" or "percent"
    value = db.Column(db.Integer, nullable=False)  # kobo if fixed, whole percent if percent
    bank_code = db.Column(db.String(20))  # only for external recipients
    account_number = db.Column(db.String(20))  # only for external recipients
    # when a rule is deleted, its history stays and the link here is just emptied
    entries = db.relationship("LedgerEntry", backref="rule")


class LedgerEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    rule_id = db.Column(db.Integer, db.ForeignKey("rule.id"))  # empty if the rule was deleted later
    cycle = db.Column(db.String(7), nullable=False)  # e.g. "2026-12"
    # copies of the rule's details at payment time, so history stays correct after edits or deletes
    label = db.Column(db.String(80), nullable=False)
    destination_type = db.Column(db.String(20), nullable=False)
    account_last4 = db.Column(db.String(4))
    amount = db.Column(db.Integer, nullable=False)  # kobo
    status = db.Column(db.String(20), nullable=False, default="completed")
    created_at = db.Column(db.DateTime, default=utcnow)

    # the same rule can never be paid twice for the same month
    __table_args__ = (db.UniqueConstraint("rule_id", "cycle"),)