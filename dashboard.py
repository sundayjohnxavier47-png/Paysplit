import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import func
from werkzeug.security import check_password_hash

from auth import current_user, login_required
from models import Disbursement, LedgerTransaction, Notification, PayIn, db, utcnow
from services import audit, ledger
from services.execution import SplitNotAllowed, can_disburse, execute_split
from services.money import naira, parse_decimal
from services.notifications import notify
from services.splitting import allocated_total, current_cycle, rule_amount

bp = Blueprint("dashboard", __name__)


def _next_pay_day(user):
    today = datetime.now(timezone.utc).date()
    day = min(user.pay_day, 28)
    candidate = today.replace(day=day)
    if candidate < today:
        candidate = (candidate.replace(day=1) + timedelta(days=32)).replace(day=day)
    return candidate


def _filtered_disbursements(user, args):
    query = Disbursement.query.filter_by(user_id=user.id)
    status = (args.get("status") or "").strip()
    cycle = (args.get("cycle") or "").strip()
    destination = (args.get("destination") or "").strip()
    search = (args.get("q") or "").strip()

    if status in ("pending", "success", "failed", "reversed", "retrying", "skipped"):
        query = query.filter_by(status=status)
    if cycle:
        query = query.filter_by(cycle=cycle)
    if destination in ("wallet", "beneficiary"):
        query = query.filter_by(destination_type=destination)
    if search:
        # A simple, index-friendly "contains" search over the fields a user can see.
        pattern = "%{}%".format(search)
        query = query.filter(
            db.or_(
                Disbursement.destination_name.ilike(pattern),
                Disbursement.provider_reference.ilike(pattern),
                Disbursement.failure_reason.ilike(pattern),
            )
        )
    return query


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
        email_verified=user.email_verified_at is not None,
        income_missing=user.expected_income <= 0,
    )


@bp.route("/plan", methods=["POST"])
@login_required
def update_plan():
    user = current_user()
    income = parse_decimal(request.form.get("expected_income", ""))
    pay_day_raw = parse_decimal(request.form.get("pay_day", ""))

    if income is None or income <= 0 or income * 100 != int(income * 100):
        flash("Enter a valid expected income (at most 2 decimal places).")
        return redirect(url_for("auth.settings"))
    if pay_day_raw is None or pay_day_raw != int(pay_day_raw) or not 1 <= pay_day_raw <= 28:
        flash("Pay day must be a whole number from 1 to 28.")
        return redirect(url_for("auth.settings"))

    income_kobo = int(income * 100)
    # A lower expected income must not make existing rules impossible to explain.
    if allocated_total(user, income_kobo) > income_kobo:
        flash("Your active rules add up to more than that income. Edit or pause them first.")
        return redirect(url_for("auth.settings"))

    user.expected_income = income_kobo
    user.pay_day = int(pay_day_raw)
    db.session.commit()
    audit.log(user, "plan_updated", "user", user.id)
    flash("Plan saved.")
    return redirect(url_for("auth.settings"))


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
    # Demo-only: let the user ask for one simulated provider refusal, so the
    # failed-transfer state can be demonstrated.
    if (
        current_app.config["PAYMENTS_MODE"] == "demo"
        and request.form.get("simulate_failure")
    ):
        getattr(provider, "fail_next_transfer", lambda: None)()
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
        audit.log(user, "split_run_manual", "split_run", summary.run.id)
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


@bp.route("/guide")
@login_required
def guide():
    """A short, always-available walkthrough of the app."""
    return render_template("guide.html")


@bp.route("/demo/pay-in", methods=["POST"])
@login_required
def demo_pay_in():
    """Credit the collection account with simulated salary. Demo mode only."""
    if current_app.config["PAYMENTS_MODE"] != "demo":
        abort(404)

    user = current_user()
    if not can_disburse(user):
        flash("Complete verification and open a demo collection account first.")
        return redirect(url_for("dashboard.index"))

    amount = parse_decimal(request.form.get("amount", ""))
    if amount is None or amount <= 0 or amount * 100 != int(amount * 100):
        flash("Enter a salary amount greater than zero (at most 2 decimal places).")
        return redirect(url_for("dashboard.index"))

    kobo = int(amount * 100)
    reference = "demo_payin_" + uuid.uuid4().hex[:16]
    pay_in = PayIn(
        user_id=user.id,
        provider_reference=reference,
        amount=kobo,
        sender_name="DEMO EMPLOYER",
        paid_at=utcnow(),
    )
    db.session.add(pay_in)
    db.session.commit()

    ledger.record_pay_in(user.id, reference, kobo, "DEMO salary pay-in")
    db.session.commit()

    audit.log(user, "demo_pay_in", "pay_in", pay_in.id)
    notify(
        user,
        "demo_pay_in",
        "DEMO salary received",
        "A simulated salary of {} was added to your collection account. "
        "No real money moved.".format(naira(kobo)),
        link="/dashboard",
        dedupe_key="demo_payin:" + reference,
    )
    flash(
        "DEMO salary of {} added to your collection account. "
        "No real money moved.".format(naira(kobo))
    )
    return redirect(url_for("dashboard.index"))


@bp.route("/history")
@login_required
def history():
    user = current_user()
    page = max(request.args.get("page", 1, type=int), 1)
    pagination = _filtered_disbursements(user, request.args).order_by(
        Disbursement.created_at.desc(), Disbursement.id.desc()
    ).paginate(page=page, per_page=20, error_out=False)

    pay_ins = (
        PayIn.query.filter_by(user_id=user.id)
        .order_by(PayIn.created_at.desc(), PayIn.id.desc())
        .limit(10)
        .all()
    )
    total = db.session.query(func.coalesce(func.sum(Disbursement.amount), 0)).filter(
        Disbursement.user_id == user.id, Disbursement.status == "success"
    ).scalar()
    cycles = [
        row[0]
        for row in db.session.query(Disbursement.cycle)
        .filter(Disbursement.user_id == user.id)
        .distinct()
        .order_by(Disbursement.cycle.desc())
        .all()
    ]
    filters = {
        "status": request.args.get("status", ""),
        "cycle": request.args.get("cycle", ""),
        "destination": request.args.get("destination", ""),
        "q": request.args.get("q", ""),
    }
    return render_template(
        "history.html",
        pagination=pagination,
        disbursements=pagination.items,
        pay_ins=pay_ins,
        total=int(total),
        cycles=cycles,
        filters=filters,
    )


@bp.route("/disbursements/<int:disbursement_id>")
@login_required
def disbursement_detail(disbursement_id):
    user = current_user()
    item = Disbursement.query.filter_by(
        id=disbursement_id, user_id=user.id
    ).first_or_404()
    pattern = "split:{}:%:{}:%".format(item.split_run_id, item.id)
    ledger_transactions = (
        LedgerTransaction.query.filter(
            LedgerTransaction.user_id == user.id,
            LedgerTransaction.reference.like(pattern),
        )
        .order_by(LedgerTransaction.id)
        .all()
    )
    return render_template(
        "transaction_detail.html",
        item=item,
        ledger_transactions=ledger_transactions,
    )


@bp.route("/disbursements/<int:disbursement_id>/receipt")
@login_required
def receipt(disbursement_id):
    user = current_user()
    item = Disbursement.query.filter_by(
        id=disbursement_id, user_id=user.id
    ).first_or_404()
    return render_template("receipt.html", item=item, user=user)


@bp.route("/statements.csv")
@login_required
def statement_csv():
    user = current_user()
    items = _filtered_disbursements(user, request.args).order_by(
        Disbursement.created_at.desc(), Disbursement.id.desc()
    ).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Date (UTC)", "Cycle", "Destination", "Type", "Requested (kobo)",
            "Paid (kobo)", "Status", "Outcome", "Reference", "Note",
        ]
    )
    for item in items:
        writer.writerow(
            [
                item.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                item.cycle,
                item.destination_name,
                item.destination_type,
                item.desired_amount,
                item.amount,
                item.status,
                item.outcome,
                item.provider_reference or "",
                item.failure_reason or "",
            ]
        )

    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = (
        "attachment; filename=paysplit-statement.csv"
    )
    return response


@bp.route("/export.json")
@login_required
def export_json():
    user = current_user()
    data = {
        "exported_at": utcnow().isoformat(),
        "user": {
            "email": user.email,
            "full_name": user.full_name,
            "expected_income_kobo": user.expected_income,
            "pay_day": user.pay_day,
            "email_verified": user.email_verified_at is not None,
        },
        "wallets": [
            {
                "name": wallet.name,
                "target_amount_kobo": wallet.target_amount,
                "balance_kobo": ledger.wallet_balance(wallet),
            }
            for wallet in user.wallets
        ],
        "beneficiaries": [
            {
                "name": beneficiary.name,
                "bank_code": beneficiary.bank_code,
                "bank_name": beneficiary.bank_name,
                "account_number": beneficiary.account_number,
                "account_name": beneficiary.account_name,
            }
            for beneficiary in user.beneficiaries
        ],
        "rules": [
            {
                "priority": rule.priority,
                "active": rule.active,
                "split_type": rule.split_type,
                "value": rule.value,
                "wallet": rule.wallet.name if rule.wallet else None,
                "beneficiary": rule.beneficiary.name if rule.beneficiary else None,
            }
            for rule in user.rules
        ],
        "pay_ins": [
            {
                "reference": pay_in.provider_reference,
                "amount_kobo": pay_in.amount,
                "sender": pay_in.sender_name,
                "paid_at": pay_in.paid_at.isoformat() if pay_in.paid_at else None,
            }
            for pay_in in user.pay_ins
        ],
        "disbursements": [
            {
                "date": item.created_at.isoformat(),
                "cycle": item.cycle,
                "destination": item.destination_name,
                "type": item.destination_type,
                "desired_amount_kobo": item.desired_amount,
                "amount_kobo": item.amount,
                "status": item.status,
                "outcome": item.outcome,
                "reference": item.provider_reference,
                "note": item.failure_reason,
            }
            for item in Disbursement.query.filter_by(user_id=user.id)
            .order_by(Disbursement.id)
            .all()
        ],
        "notifications": [
            {
                "kind": row.kind,
                "title": row.title,
                "body": row.body,
                "created_at": row.created_at.isoformat(),
                "read": row.read_at is not None,
            }
            for row in Notification.query.filter_by(user_id=user.id)
            .order_by(Notification.id)
            .all()
        ],
    }
    response = jsonify(data)
    response.headers["Content-Disposition"] = (
        "attachment; filename=paysplit-export.json"
    )
    return response


@bp.route("/notifications")
@login_required
def notifications():
    user = current_user()
    rows = (
        Notification.query.filter_by(user_id=user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(100)
        .all()
    )
    return render_template("notifications.html", rows=rows)


@bp.route("/notifications/read", methods=["POST"])
@login_required
def mark_notifications_read():
    user = current_user()
    Notification.query.filter_by(user_id=user.id, read_at=None).update(
        {"read_at": utcnow()}
    )
    db.session.commit()
    flash("Notifications marked as read.")
    return redirect(url_for("dashboard.notifications"))
