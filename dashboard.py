from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash

from auth import current_user, login_required
from models import Disbursement, PayIn, db
from services import ledger
from services.execution import SplitNotAllowed, can_disburse, execute_split
from services.money import naira, parse_decimal
from services.splitting import allocated_total, current_cycle, rule_amount

bp = Blueprint("dashboard", __name__)


def _next_pay_day(user):
    today = datetime.now(timezone.utc).date()
    day = min(user.pay_day, 28)
    candidate = today.replace(day=day)
    if candidate < today:
        candidate = (candidate.replace(day=1) + timedelta(days=32)).replace(day=day)
    return candidate


@bp.route("/dashboard")
@login_required
def index():
    user = current_user()
    rules = sorted(user.rules, key=lambda rule: (rule.priority, rule.id))
    rule_rows = [(rule, rule_amount(rule, user.expected_income)) for rule in rules]
    allocated = allocated_total(user, user.expected_income)
    wallets = [(wallet, ledger.wallet_balance(wallet)) for wallet in user.wallets]

    return render_template(
        "dashboard.html",
        user=user,
        rules=rule_rows,
        wallets=wallets,
        allocated=allocated,
        remaining=max(user.expected_income - allocated, 0),
        collection=ledger.collection_balance(user.id),
        cycle=current_cycle(),
        next_pay_day=_next_pay_day(user),
        can_disburse=can_disburse(user),
        kyc=user.kyc,
        account=user.collection_account,
    )


@bp.route("/plan", methods=["POST"])
@login_required
def update_plan():
    user = current_user()
    income = parse_decimal(request.form.get("expected_income", ""))
    pay_day_raw = parse_decimal(request.form.get("pay_day", ""))

    if income is None or income <= 0 or income * 100 != int(income * 100):
        flash("Enter a valid expected income (at most 2 decimal places).")
        return redirect(url_for("dashboard.index"))
    if pay_day_raw is None or pay_day_raw != int(pay_day_raw) or not 1 <= pay_day_raw <= 28:
        flash("Pay day must be a whole number from 1 to 28.")
        return redirect(url_for("dashboard.index"))

    income_kobo = int(income * 100)
    # A lower expected income must not make existing rules impossible to explain.
    if allocated_total(user, income_kobo) > income_kobo:
        flash("Your active rules add up to more than that income. Edit or pause them first.")
        return redirect(url_for("dashboard.index"))

    user.expected_income = income_kobo
    user.pay_day = int(pay_day_raw)
    db.session.commit()
    flash("Plan saved.")
    return redirect(url_for("dashboard.index"))


@bp.route("/split", methods=["POST"])
@login_required
def run_split_now():
    user = current_user()

    # A second proof of identity before money moves, in case the browser is left open.
    if not check_password_hash(user.password_hash, request.form.get("password", "")):
        flash("Wrong password. Nothing was paid.")
        return redirect(url_for("dashboard.index"))

    if not can_disburse(user):
        flash("Finish identity verification and open a collection account first.")
        return redirect(url_for("dashboard.index"))

    if ledger.collection_balance(user.id) <= 0:
        flash("There is no money in your collection account to split yet.")
        return redirect(url_for("dashboard.index"))

    provider = current_app.extensions["payment_provider"]
    try:
        summary = execute_split(user, provider, trigger="manual")
    except SplitNotAllowed as exc:
        flash(str(exc))
    except Exception:
        # The pending-first rows make a retry safe; never pay twice.
        db.session.rollback()
        current_app.logger.exception("Manual split failed for user %s", user.id)
        flash("Something went wrong. No payment was made twice; please try again.")
    else:
        if summary.already_ran:
            flash("The split for {} has already run.".format(summary.run.cycle))
        else:
            message = "Split for {}: {} payments, {} moved.".format(
                summary.run.cycle, summary.paid, naira(summary.moved)
            )
            if summary.problems:
                message += " {} payment(s) need attention. See History.".format(
                    summary.problems
                )
            if summary.skipped:
                message += " {} rule(s) were skipped.".format(summary.skipped)
            if summary.partial:
                message += " {} rule(s) were partly paid.".format(summary.partial)
            flash(message)
    return redirect(url_for("dashboard.index"))


@bp.route("/history")
@login_required
def history():
    user = current_user()
    disbursements = (
        Disbursement.query.filter_by(user_id=user.id)
        .order_by(Disbursement.created_at.desc(), Disbursement.id.desc())
        .limit(200)
        .all()
    )
    pay_ins = (
        PayIn.query.filter_by(user_id=user.id)
        .order_by(PayIn.created_at.desc(), PayIn.id.desc())
        .limit(50)
        .all()
    )
    moved = sum(item.amount for item in disbursements if item.status == "success")
    return render_template(
        "history.html", disbursements=disbursements, pay_ins=pay_ins, total=moved
    )
