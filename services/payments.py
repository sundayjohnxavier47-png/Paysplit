import requests
from flask import current_app

API = "https://api.paystack.co"


class PaymentError(Exception):
    """Paystack clearly said no, so the money did NOT move."""


class PaymentUnknown(Exception):
    """No clear answer (timeout, network, server error): the money may or may not have moved."""


# one place that talks to Paystack and sorts every outcome into the two errors above
def _call(method, path, payload=None):
    key = current_app.config["PAYSTACK_SECRET_KEY"]
    if not key:
        raise PaymentError("Paystack key is not set on the server.")

    try:
        response = requests.request(
            method,
            API + path,
            json=payload,
            headers={"Authorization": "Bearer " + key},
            timeout=20,
        )
    except requests.RequestException as exc:
        raise PaymentUnknown("No response from Paystack ({}).".format(exc.__class__.__name__))

    if response.status_code >= 500:
        raise PaymentUnknown("Paystack server error (HTTP {}).".format(response.status_code))

    try:
        body = response.json()
    except ValueError:
        raise PaymentUnknown("Unreadable reply from Paystack (HTTP {}).".format(response.status_code))

    if not response.ok or not body.get("status"):
        raise PaymentError(body.get("message", "Paystack rejected the request."))
    return body["data"]


# creates the bank account as a Paystack "recipient" once, then reuses the saved code
def ensure_recipient(rule):
    if rule.recipient_code:
        return rule.recipient_code
    try:
        data = _call("POST", "/transferrecipient", {
            "type": "nuban",
            "name": rule.label,
            "account_number": rule.account_number,
            "bank_code": rule.bank_code,
            "currency": "NGN",
        })
    except PaymentUnknown as exc:
        # no money has moved yet, so this is safe to treat as a plain failure
        raise PaymentError(str(exc))
    rule.recipient_code = data["recipient_code"]
    return rule.recipient_code


# sends the money; returns ("completed" or "pending", note)
def send_transfer(rule, amount_kobo, reference):
    # simulation mode: nothing is sent anywhere, and the history says so in plain words
    if current_app.config.get("PAYMENT_MODE") == "simulate":
        return "completed", "Simulated: no real transfer was made."

    recipient = ensure_recipient(rule)
    data = _call("POST", "/transfer", {
        "source": "balance",
        "amount": amount_kobo,
        "currency": "NGN",
        "recipient": recipient,
        "reference": reference,
        "reason": "PaySplit: " + rule.label,
    })
    status = data.get("status")
    if status == "success":
        return "completed", None
    if status in ("failed", "reversed"):
        raise PaymentError("Paystack transfer status: {}".format(status))
    # "pending" or "otp": accepted but not confirmed, so we don't count it as paid
    return "pending", "Paystack transfer status: {}".format(status)