"""Audit log for sensitive actions.

Never pass a BVN/NIN, selfie, token or secret into `detail`.
"""

from flask import has_request_context, request

from models import AuditLog, db


def log(user, action, entity_type=None, entity_id=None, detail=None):
    row = AuditLog(
        user_id=user.id if user else None,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        detail=(detail or "")[:500] or None,
        ip=request.remote_addr if has_request_context() else None,
        user_agent=(
            request.user_agent.string[:300] if has_request_context() else None
        ),
    )
    db.session.add(row)
    db.session.commit()
    return row
