import threading
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from flask import current_app

from models import db, User
from services.splitting import run_split

_lock = threading.Lock()
_scheduler = None


# pays every user whose pay day has arrived and who hasn't been paid this month yet
# returns a list of (email, payments_made, kobo_moved) for the users who were paid
def run_due_splits():
    now = datetime.now(timezone.utc)
    cycle = now.strftime("%Y-%m")
    results = []

    for user in User.query.filter(User.monthly_income > 0).all():
        if not user.rules or now.day < user.pay_day:
            continue
        try:
            made, moved = run_split(user, cycle)
        except Exception:
            # one user's failure must never stop everyone else from being paid
            db.session.rollback()
            current_app.logger.exception("Split failed for user %s", user.id)
            continue
        if made:
            results.append((user.email, made, moved))
    return results


# starts the hourly background check; safe to call many times, it only starts once per process
def start_scheduler(app):
    global _scheduler
    with _lock:
        if _scheduler is not None:
            return

        def job():
            # background threads have no request, so we open the app context ourselves
            with app.app_context():
                run_due_splits()

        _scheduler = BackgroundScheduler()
        # first check runs right away (catches up if the server was off on pay day), then hourly
        _scheduler.add_job(
            job, "interval", hours=1, next_run_time=datetime.now(timezone.utc), id="due-splits"
        )
        _scheduler.start()