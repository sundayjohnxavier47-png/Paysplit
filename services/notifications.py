"""In-app and email notifications.

A notification is always written in-app first. Email is best effort: if SMTP
is not configured, the in-app copy still exists and the status says so.
"""

from flask import current_app, has_request_context, request
from sqlalchemy.exc import IntegrityError

from models import Notification, db, utcnow
from services.mailer import MailNotConfigured


def _external_link(link):
    if link and link.startswith("/") and has_request_context():
        return request.url_root.rstrip("/") + link
    return link


def notify(user, kind, title, body, *, link=None, email=False, dedupe_key=None):
    if dedupe_key:
        existing = Notification.query.filter_by(
            user_id=user.id, dedupe_key=dedupe_key
        ).first()
        if existing is not None:
            return existing

    row = Notification(
        user_id=user.id,
        kind=kind,
        title=title,
        body=body,
        channel="in_app",
        link=link,
        dedupe_key=dedupe_key,
    )
    db.session.add(row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return Notification.query.filter_by(
            user_id=user.id, dedupe_key=dedupe_key
        ).first()

    if email and user.email_verified_at is not None:
        message = body
        link_for_email = _external_link(link)
        if link_for_email:
            message += "\n\n" + link_for_email
        try:
            current_app.extensions["mailer"].send(user.email, title, message)
            row.sent_at = utcnow()
            row.email_status = "sent"
        except MailNotConfigured:
            row.email_status = "not_configured"
        except Exception:
            current_app.logger.exception("Notification email failed")
            row.email_status = "failed"
        db.session.commit()

    return row


def unread_count(user_id):
    return Notification.query.filter_by(user_id=user_id, read_at=None).count()
