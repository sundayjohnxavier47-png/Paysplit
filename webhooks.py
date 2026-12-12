"""Public webhook endpoint.

HePaid must reach this over HTTPS. The signature is checked before anything is
stored or paid. Duplicate event ids are acknowledged without being processed
twice.
"""

from flask import Blueprint, current_app, jsonify, request
from werkzeug.exceptions import HTTPException

from services.ports import WebhookVerificationError
from services.webhooks import handle_hepaid_webhook

bp = Blueprint("webhooks", __name__)


@bp.route("/webhooks/hepaid", methods=["POST"])
def hepaid():
    provider = current_app.extensions["payment_provider"]
    try:
        _row, result = handle_hepaid_webhook(
            request.headers, request.get_data(), provider
        )
    except WebhookVerificationError:
        return jsonify({"error": "invalid signature"}), 400
    except HTTPException:
        # An oversized body is not a processing failure; let Flask's own 413
        # handler answer with a real status code instead of a 500.
        raise
    except Exception:
        # Give the provider a reason to retry. The event row is marked failed,
        # so the retry is allowed to process it again.
        current_app.logger.exception("HePaid webhook failed")
        return jsonify({"error": "processing failed"}), 500
    return jsonify({"status": result}), 200
