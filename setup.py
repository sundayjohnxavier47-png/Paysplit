"""Setup pages: savings wallets, bank beneficiaries and split rules."""

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from auth import current_user, login_required
from models import Beneficiary, Disbursement, LedgerEntry, Rule, Wallet, db, utcnow
from services import audit, ledger
from services.money import parse_decimal
from services.ports import ProviderError, ProviderUnavailable
from services.splitting import next_priority, parse_rule_form, rule_to_form

bp = Blueprint("setup", __name__)


def _provider():
    return current_app.extensions["payment_provider"]


def _parse_target(raw):
    """An optional savings target, in kobo, or None."""
    text = (raw or "").strip()
    if not text:
        return None, None
    amount = parse_decimal(text)
    if amount is None or amount <= 0 or amount * 100 != int(amount * 100):
        return None, "Target must be greater than zero with at most 2 decimal places."
    return int(amount * 100), None


def _wallet_is_used(wallet):
    if Rule.query.filter_by(user_id=wallet.user_id, wallet_id=wallet.id).first():
        return True
    if Disbursement.query.filter_by(wallet_id=wallet.id).first() is not None:
        return True
    account = ledger.get_account(wallet.user_id, "wallet", wallet_id=wallet.id)
    return (
        account is not None
        and LedgerEntry.query.filter_by(account_id=account.id).first() is not None
    )


def _beneficiary_is_used(beneficiary):
    if Rule.query.filter_by(
        user_id=beneficiary.user_id, beneficiary_id=beneficiary.id
    ).first():
        return True
    return Disbursement.query.filter_by(beneficiary_id=beneficiary.id).first() is not None


# ---------- savings wallets ----------

@bp.route("/wallets", methods=["GET", "POST"])
@login_required
def wallets():
    user = current_user()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        target, error = _parse_target(request.form.get("target_amount", ""))

        if not name:
            flash("Give the wallet a name.")
        elif error:
            flash(error)
        elif Wallet.query.filter_by(user_id=user.id, name=name).first():
            flash("You already have a wallet with that name.")
        else:
            wallet = Wallet(user_id=user.id, name=name, target_amount=target)
            db.session.add(wallet)
            db.session.commit()
            audit.log(user, "wallet_created", "wallet", wallet.id)
            flash("Savings wallet created.")
            return redirect(url_for("setup.wallets"))

    rows = [(wallet, ledger.wallet_balance(wallet)) for wallet in user.wallets]
    return render_template("wallets.html", wallets=rows, form=request.form)


@bp.route("/wallets/<int:wallet_id>/edit", methods=["GET", "POST"])
@login_required
def edit_wallet(wallet_id):
    user = current_user()
    wallet = Wallet.query.filter_by(id=wallet_id, user_id=user.id).first_or_404()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        target, error = _parse_target(request.form.get("target_amount", ""))
        duplicate = Wallet.query.filter(
            Wallet.user_id == user.id, Wallet.name == name, Wallet.id != wallet.id
        ).first()

        if not name:
            flash("Give the wallet a name.")
        elif error:
            flash(error)
        elif duplicate:
            flash("You already have a wallet with that name.")
        else:
            wallet.name = name
            wallet.target_amount = target
            db.session.commit()
            audit.log(user, "wallet_updated", "wallet", wallet.id)
            flash("Wallet updated.")
            return redirect(url_for("setup.wallets"))
        values = request.form
    else:
        values = {
            "name": wallet.name,
            "target_amount": (
                "{:.2f}".format(wallet.target_amount / 100) if wallet.target_amount else ""
            ),
        }

    return render_template(
        "wallet_form.html",
        wallet=wallet,
        values=values,
        balance=ledger.wallet_balance(wallet),
    )


@bp.route("/wallets/<int:wallet_id>/delete", methods=["POST"])
@login_required
def delete_wallet(wallet_id):
    user = current_user()
    wallet = Wallet.query.filter_by(id=wallet_id, user_id=user.id).first_or_404()
    if _wallet_is_used(wallet) or ledger.wallet_balance(wallet) != 0:
        flash("That wallet has a rule or history, so it cannot be deleted. Pause its rule first.")
        return redirect(url_for("setup.wallets"))
    wallet_id = wallet.id
    db.session.delete(wallet)
    db.session.commit()
    audit.log(user, "wallet_deleted", "wallet", wallet_id)
    flash("Wallet deleted.")
    return redirect(url_for("setup.wallets"))


# ---------- bank beneficiaries ----------

@bp.route("/beneficiaries", methods=["GET", "POST"])
@login_required
def beneficiaries():
    user = current_user()
    banks = []
    bank_error = None
    try:
        banks = _provider().list_banks()
    except (ProviderError, ProviderUnavailable) as exc:
        bank_error = str(exc)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        bank_code = request.form.get("bank_code", "").strip()
        account_number = request.form.get("account_number", "").strip()

        if not name:
            flash("Give this beneficiary a name.")
        elif not bank_code:
            flash("Choose a bank.")
        elif not (account_number.isdigit() and len(account_number) == 10):
            flash("Account number must be exactly 10 digits.")
        elif Beneficiary.query.filter_by(
            user_id=user.id, bank_code=bank_code, account_number=account_number
        ).first():
            flash("That bank account is already saved.")
        else:
            # Requirement: name enquiry must succeed BEFORE we save the beneficiary.
            try:
                resolved = _provider().resolve_account(
                    bank_code=bank_code, account_number=account_number
                )
            except ProviderError as exc:
                flash("HePaid could not verify that account: {}".format(exc))
            except ProviderUnavailable:
                flash("HePaid is unavailable right now. Try again in a moment.")
            else:
                if not resolved.account_name:
                    flash("HePaid returned no account name, so this account was not saved.")
                else:
                    beneficiary = Beneficiary(
                        user_id=user.id,
                        name=name,
                        bank_code=bank_code,
                        bank_name=resolved.bank_name,
                        account_number=account_number,
                        account_name=resolved.account_name,
                        verified_at=utcnow(),
                    )
                    db.session.add(beneficiary)
                    db.session.commit()
                    audit.log(
                        user, "beneficiary_created", "beneficiary", beneficiary.id
                    )
                    flash("Beneficiary verified and saved.")
                    return redirect(url_for("setup.beneficiaries"))

    rows = [
        (beneficiary, Rule.query.filter_by(
            user_id=user.id, beneficiary_id=beneficiary.id
        ).first())
        for beneficiary in user.beneficiaries
    ]
    return render_template(
        "beneficiaries.html",
        rows=rows,
        banks=banks,
        bank_error=bank_error,
        form=request.form,
    )


@bp.route("/beneficiaries/<int:beneficiary_id>/delete", methods=["POST"])
@login_required
def delete_beneficiary(beneficiary_id):
    user = current_user()
    beneficiary = Beneficiary.query.filter_by(
        id=beneficiary_id, user_id=user.id
    ).first_or_404()
    if _beneficiary_is_used(beneficiary):
        flash("That beneficiary has a rule or history, so it cannot be deleted.")
        return redirect(url_for("setup.beneficiaries"))
    beneficiary_id = beneficiary.id
    db.session.delete(beneficiary)
    db.session.commit()
    audit.log(user, "beneficiary_deleted", "beneficiary", beneficiary_id)
    flash("Beneficiary deleted.")
    return redirect(url_for("setup.beneficiaries"))


# ---------- rules ----------

@bp.route("/rules/new", methods=["GET", "POST"])
@login_required
def new_rule():
    user = current_user()
    if request.method == "POST":
        data, error = parse_rule_form(user, request.form)
        if error:
            flash(error)
        else:
            rule = Rule(user_id=user.id, **data)
            db.session.add(rule)
            db.session.commit()
            audit.log(user, "rule_created", "rule", rule.id)
            flash("Rule added.")
            return redirect(url_for("dashboard.index"))
        values = request.form
    else:
        values = {
            "destination": "",
            "split_type": "fixed",
            "value": "",
            "priority": str(next_priority(user)),
            "active": True,
        }

    return render_template(
        "rule_form.html",
        rule=None,
        values=values,
        wallets=user.wallets,
        beneficiaries=user.beneficiaries,
        income_missing=user.expected_income <= 0,
    )


@bp.route("/rules/<int:rule_id>/edit", methods=["GET", "POST"])
@login_required
def edit_rule(rule_id):
    user = current_user()
    rule = Rule.query.filter_by(id=rule_id, user_id=user.id).first_or_404()

    if request.method == "POST":
        data, error = parse_rule_form(user, request.form, skip_rule_id=rule.id)
        if error:
            flash(error)
        else:
            for key, value in data.items():
                setattr(rule, key, value)
            db.session.commit()
            audit.log(user, "rule_updated", "rule", rule.id)
            flash("Rule updated.")
            return redirect(url_for("dashboard.index"))
        values = request.form
    else:
        values = rule_to_form(rule)

    return render_template(
        "rule_form.html",
        rule=rule,
        values=values,
        wallets=user.wallets,
        beneficiaries=user.beneficiaries,
        income_missing=user.expected_income <= 0,
    )


@bp.route("/rules/<int:rule_id>/toggle", methods=["POST"])
@login_required
def toggle_rule(rule_id):
    user = current_user()
    rule = Rule.query.filter_by(id=rule_id, user_id=user.id).first_or_404()
    rule.active = not rule.active
    db.session.commit()
    audit.log(
        user, "rule_activated" if rule.active else "rule_paused", "rule", rule.id
    )
    flash("Rule {}.".format("activated" if rule.active else "paused"))
    return redirect(url_for("dashboard.index"))


@bp.route("/rules/<int:rule_id>/delete", methods=["POST"])
@login_required
def delete_rule(rule_id):
    user = current_user()
    rule = Rule.query.filter_by(id=rule_id, user_id=user.id).first_or_404()
    rule_id = rule.id
    # Keep the payment history; the stored destination snapshot still explains it.
    Disbursement.query.filter_by(rule_id=rule_id).update({"rule_id": None})
    db.session.delete(rule)
    db.session.commit()
    audit.log(user, "rule_deleted", "rule", rule_id)
    flash("Rule deleted.")
    return redirect(url_for("dashboard.index"))
