from flask import Blueprint, render_template, request, redirect, url_for, flash
from werkzeug.security import check_password_hash

from auth import login_required, current_user
from models import db, Rule, LedgerEntry
from services.money import naira, parse_decimal
from services.splitting import (
    rule_amount,
    total_allocated,
    parse_rule_form,
    rule_to_form,
    current_cycle,
    run_split,
    savings_balance,
)

bp = Blueprint("dashboard", __name__)


@bp.route("/dashboard")
@login_required
def index():
    user = current_user()
    rules = [(r, rule_amount(r, user.monthly_income)) for r in user.rules]
    allocated = sum(amount for _, amount in rules)
    return render_template(
        "dashboard.html",
        user=user,
        rules=rules,
        allocated=allocated,
        remaining=user.monthly_income - allocated,
        saved=savings_balance(user),
        cycle=current_cycle(),
    )


@bp.route("/income", methods=["POST"])
@login_required
def update_income():
    user = current_user()
    income = parse_decimal(request.form.get("monthly_income", ""))
    pay_day_raw = parse_decimal(request.form.get("pay_day", ""))

    if income is None or income <= 0 or income * 100 != int(income * 100):
        flash("Enter a valid monthly income (at most 2 decimal places).")
        return redirect(url_for("dashboard.index"))
    if pay_day_raw is None or pay_day_raw != int(pay_day_raw) or not 1 <= pay_day_raw <= 28:
        flash("Pay day must be a whole number from 1 to 28.")
        return redirect(url_for("dashboard.index"))

    income_kobo = int(income * 100)
    # a lower income must not break rules the user already saved
    if total_allocated(user, income_kobo) > income_kobo:
        flash("Your existing rules add up to more than that income. Edit your rules first.")
        return redirect(url_for("dashboard.index"))

    user.monthly_income = income_kobo
    user.pay_day = int(pay_day_raw)
    db.session.commit()
    flash("Income saved.")
    return redirect(url_for("dashboard.index"))


@bp.route("/rules/new", methods=["GET", "POST"])
@login_required
def new_rule():
    user = current_user()
    if request.method == "POST":
        data, error = parse_rule_form(user, request.form)
        if error:
            flash(error)
        else:
            db.session.add(Rule(user_id=user.id, **data))
            db.session.commit()
            flash("Rule added.")
            return redirect(url_for("dashboard.index"))
    values = request.form if request.method == "POST" else {}
    return render_template("rule_form.html", rule=None, values=values)


@bp.route("/rules/<int:rule_id>/edit", methods=["GET", "POST"])
@login_required
def edit_rule(rule_id):
    user = current_user()
    # only finds the rule if it belongs to the logged-in user, otherwise 404
    rule = Rule.query.filter_by(id=rule_id, user_id=user.id).first_or_404()
    if request.method == "POST":
        data, error = parse_rule_form(user, request.form, skip_rule_id=rule.id)
        if error:
            flash(error)
        else:
            bank_changed = (
                data["bank_code"] != rule.bank_code
                or data["account_number"] != rule.account_number
            )
            for key, val in data.items():
                setattr(rule, key, val)
            if bank_changed:
                # new bank details need a fresh Paystack recipient
                rule.recipient_code = None
            db.session.commit()
            flash("Rule updated.")
            return redirect(url_for("dashboard.index"))
        values = request.form
    else:
        values = rule_to_form(rule)
    return render_template("rule_form.html", rule=rule, values=values)


@bp.route("/rules/<int:rule_id>/delete", methods=["POST"])
@login_required
def delete_rule(rule_id):
    user = current_user()
    rule = Rule.query.filter_by(id=rule_id, user_id=user.id).first_or_404()
    db.session.delete(rule)
    db.session.commit()
    flash("Rule deleted.")
    return redirect(url_for("dashboard.index"))


# stands in for "salary arrived": applies every rule for the current month,
# but only after the user proves it is really them by typing their password again
@bp.route("/split", methods=["POST"])
@login_required
def run_split_now():
    user = current_user()

    if not check_password_hash(user.password_hash, request.form.get("password", "")):
        flash("Wrong password. Nothing was paid.")
        return redirect(url_for("dashboard.index"))

    cycle = current_cycle()
    if user.monthly_income <= 0 or not user.rules:
        flash("Set your income and add at least one rule first.")
        return redirect(url_for("dashboard.index"))

    made, moved, problems = run_split(user, cycle)
    if made == 0 and problems == 0:
        flash("Nothing to pay: the split for {} has already run.".format(cycle))
    else:
        message = "Split for {}: {} payments completed, totalling {}.".format(cycle, made, naira(moved))
        if problems:
            message += " {} payment(s) did not complete. See History for details.".format(problems)
        flash(message)
    return redirect(url_for("dashboard.index"))


@bp.route("/history")
@login_required
def history():
    user = current_user()
    entries = (
        LedgerEntry.query.filter_by(user_id=user.id)
        .order_by(LedgerEntry.created_at.desc(), LedgerEntry.id.desc())
        .all()
    )
    completed_total = sum(e.amount for e in entries if e.status == "completed")
    return render_template("history.html", entries=entries, total=completed_total)