"""One-time email links for verification and password reset.

Only a SHA-256 hash of the token is stored. The raw token exists only in the
email link, so a database leak cannot be used to take over an account.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from models import EmailToken, db, utcnow

VERIFY_EMAIL = "verify_email"
RESET_PASSWORD = "reset_password"


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(value):
    # SQLite returns datetimes without a timezone; PostgreSQL keeps the offset.
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def issue(user, purpose, hours):
    now = utcnow()
    # Invalidate older unused links for the same purpose.
    EmailToken.query.filter_by(
        user_id=user.id, purpose=purpose, used_at=None
    ).update({"used_at": now})

    token = secrets.token_urlsafe(32)
    db.session.add(
        EmailToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=_hash(token),
            expires_at=now + timedelta(hours=hours),
        )
    )
    db.session.commit()
    return token


def consume(token, purpose):
    if not token:
        return None
    row = EmailToken.query.filter_by(
        token_hash=_hash(token), purpose=purpose
    ).first()
    if row is None or row.used_at is not None:
        return None
    if _aware(row.expires_at) < utcnow():
        return None

    row.used_at = utcnow()
    db.session.commit()
    return row
