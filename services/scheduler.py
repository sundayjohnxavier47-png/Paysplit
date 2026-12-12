"""Hourly pay-day check.

The scheduler only decides *when* to run. The actual work is in
`services/execution.py`, and the provider is passed in, never imported here.
"""

import threading
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from flask import current_app

from models import User, db
from services import ledger
from services.execution import can_disburse, execute_split
from services.splitting import current_cycle

_lock = threading.Lock()
_scheduler = None


def run_due_splits():
    """Run every user whose pay day has arrived and who has money waiting."""
    now = datetime.now(timezone.utc)
    cycle = current_cycle()
    provider = current_app.extensions["payment_provider"]
    results = []

    for user in User.query.all():
        if not user.rules or now.day < user.pay_day:
            continue
        if not can_disburse(user):
            continue
        if ledger.collection_balance(user.id) <= 0:
            continue
        try:
            summary = execute_split(user, provider, cycle=cycle, trigger="scheduled")
        except Exception:
            # One user's failure must never stop everyone else from being paid.
            db.session.rollback()
            current_app.logger.exception("Split failed for user %s", user.id)
            continue
        if summary.already_ran:
            continue
        if summary.paid or summary.problems or summary.skipped:
            results.append((user.email, summary.paid, summary.moved, summary.problems))
    return results


def start_scheduler(app):
    """Start the hourly check once per process."""
    global _scheduler
    with _lock:
        if _scheduler is not None:
            return

        def job():
            # Background threads have no request, so open an app context.
            with app.app_context():
                run_due_splits()

        _scheduler = BackgroundScheduler()
        _scheduler.add_job(
            job, "interval", hours=1,
            next_run_time=datetime.now(timezone.utc), id="due-splits",
        )
        _scheduler.start()
