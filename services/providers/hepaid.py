"""HePaid payments adapter.

Everything HePaid-specific lives here: the base URL, the response envelope,
Idempotency-Key headers, point-in-time statuses and the webhook signature.
"""

import hashlib
import hmac
import json
import time
import uuid
from urllib.parse import quote

import requests

from services.ports import (
    Bank,
    CollectionAccountResult,
    PaymentProvider,
    ProviderBankAccount,
    ProviderError,
    ProviderEvent,
    ProviderUnavailable,
    ResolvedAccount,
    TransactionResult,
    TransferResult,
    WebhookVerificationError,
)
from services.status import (
    normalise_account_status,
    normalise_transaction_status,
    normalise_transfer_status,
)

SIGNATURE_TOLERANCE_SECONDS = 300


def _header(headers, name):
    """HTTP headers are case-insensitive, but plain dicts in tests are not."""
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return None


class HePaidPaymentProvider(PaymentProvider):
    def __init__(self, secret_key, base_url, webhook_secret, timeout=20, session=None, clock=None):
        self.secret_key = secret_key
        self.base_url = base_url.rstrip("/")
        self.webhook_secret = webhook_secret
        self.timeout = timeout
        self.session = session or requests.Session()
        self.clock = clock or time.time

    @property
    def mode(self):
        """Which environment this key belongs to. Used to reject a live event
        delivered to a test deployment (and vice versa)."""
        if self.secret_key.startswith("hp_test_"):
            return "Test"
        if self.secret_key.startswith("hp_live_"):
            return "Live"
        return None

    # ---------- HTTP plumbing ----------

    def _request(self, method, path, *, params=None, body=None, idempotency_key=None):
        if not self.secret_key:
            raise ProviderError("HEPAID_SECRET_KEY is not set on the server.")

        headers = {
            "Authorization": "Bearer " + self.secret_key,
            "Accept": "application/json",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
            headers["Idempotency-Key"] = idempotency_key or uuid.uuid4().hex

        try:
            response = self.session.request(
                method, self.base_url + path, params=params, json=body,
                headers=headers, timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ProviderUnavailable(
                "No response from HePaid ({}).".format(exc.__class__.__name__)
            )

        # A retryable outcome. The caller must treat the result as unknown.
        if response.status_code >= 500 or response.status_code == 429:
            raise ProviderUnavailable(
                "HePaid is unavailable (HTTP {}).".format(response.status_code)
            )
        if response.status_code == 409:
            raise ProviderUnavailable("HePaid is still processing this request.")

        try:
            payload = response.json()
        except ValueError:
            raise ProviderUnavailable(
                "Unreadable reply from HePaid (HTTP {}).".format(response.status_code)
            )
        if not isinstance(payload, dict):
            raise ProviderUnavailable(
                "Unexpected reply from HePaid (HTTP {}).".format(response.status_code)
            )

        if not response.ok or payload.get("success") is False:
            error = payload.get("error") or {}
            raise ProviderError(
                error.get("message") or "HePaid rejected the request (HTTP {}).".format(
                    response.status_code
                ),
                code=error.get("code"),
                status_code=response.status_code,
            )

        return payload.get("data")

    # ---------- PaymentProvider ----------

    def create_collection_account(
        self, *, reference, customer_email, customer_name, external_id,
        identity_type, identity_number,
    ):
        # A stable key means a retry returns the first account instead of opening
        # a second one for the same user.
        identity_map = {"bvn": "Bvn", "nin": "Nin"}
        if identity_type.lower() not in identity_map:
            raise ProviderError("Identity type must be BVN or NIN.")

        body = {
            "reference": reference,
            "customer": {
                "email": customer_email,
                "name": customer_name,
                "externalId": str(external_id),
            },
            "accountName": customer_name,
            "currency": "NGN",
            "identity": {
                "type": identity_map[identity_type.lower()],
                "number": identity_number,
            },
        }
        data = self._request(
            "POST", "/virtual-accounts", body=body, idempotency_key="va_" + reference
        )
        accounts = tuple(
            ProviderBankAccount(
                bank_code=item.get("bankCode", ""),
                bank_name=item.get("bankName", ""),
                account_number=item.get("accountNumber", ""),
                account_name=item.get("accountName", ""),
            )
            for item in (data.get("accounts") or [])
        )
        return CollectionAccountResult(
            provider_reference=data.get("reference", reference),
            provider_id=data.get("id", ""),
            status=normalise_account_status(data.get("status")),
            account_name=data.get("accountName") or customer_name,
            accounts=accounts,
            failure_reason=data.get("failureReason"),
        )

    def get_collection_account(self, reference):
        data = self._request("GET", "/virtual-accounts/" + quote(reference, safe=""))
        accounts = tuple(
            ProviderBankAccount(
                bank_code=item.get("bankCode", ""),
                bank_name=item.get("bankName", ""),
                account_number=item.get("accountNumber", ""),
                account_name=item.get("accountName", ""),
            )
            for item in (data.get("accounts") or [])
        )
        return CollectionAccountResult(
            provider_reference=data.get("reference", reference),
            provider_id=data.get("id", ""),
            status=normalise_account_status(data.get("status")),
            account_name=data.get("accountName", ""),
            accounts=accounts,
            failure_reason=data.get("failureReason"),
        )

    def transfer(
        self, *, reference, amount, bank_code, bank_name, account_number,
        account_name, narration, idempotency_key,
    ):
        body = {
            "reference": reference,
            "amount": amount,
            "currency": "NGN",
            "recipient": {
                "bankCode": bank_code,
                "bankName": bank_name or None,
                "accountNumber": account_number,
                "accountName": account_name,
            },
            "narration": narration[:100],
        }
        data = self._request(
            "POST", "/transfers", body=body, idempotency_key=idempotency_key
        )
        return self._transfer_result(data, reference)

    def get_transfer(self, reference):
        data = self._request("GET", "/transfers/" + quote(reference, safe=""))
        return self._transfer_result(data, reference)

    def get_transaction(self, reference):
        data = self._request("GET", "/transactions/" + quote(reference, safe=""))
        sender = data.get("sender") or {}
        return TransactionResult(
            provider_reference=data.get("reference", reference),
            provider_id=data.get("id", ""),
            status=normalise_transaction_status(data.get("status")),
            amount=int(data.get("amount") or 0),
            amount_paid=int(data.get("amountPaid") or 0),
            currency=data.get("currency", "NGN"),
            source=data.get("source"),
            virtual_account_id=data.get("virtualAccountId"),
            sender_name=sender.get("accountName"),
            paid_at=data.get("paidAt"),
        )

    def _transfer_result(self, data, fallback_reference):
        return TransferResult(
            provider_reference=data.get("reference", fallback_reference),
            provider_id=data.get("id", ""),
            status=normalise_transfer_status(data.get("status")),
            failure_reason=data.get("failureReason"),
            fee=int(data.get("fee") or 0),
            amount=int(data.get("amount") or 0),
        )

    def resolve_account(self, *, bank_code, account_number):
        data = self._request(
            "GET", "/banks/resolve",
            params={
                "currency": "NGN",
                "bankCode": bank_code,
                "accountNumber": account_number,
            },
        )
        return ResolvedAccount(
            bank_code=data.get("bankCode", bank_code),
            bank_name=data.get("bankName") or "",
            account_number=data.get("accountNumber", account_number),
            account_name=data.get("accountName", ""),
        )

    def list_banks(self):
        data = self._request("GET", "/banks", params={"currency": "NGN"})
        return [
            Bank(code=item.get("code", ""), name=item.get("name", ""), logo_url=item.get("logoUrl"))
            for item in (data or [])
        ]

    # ---------- webhooks ----------

    def handle_webhook(self, headers, raw_body):
        signature = _header(headers, "HePaid-Signature")
        if not signature:
            raise WebhookVerificationError("Missing HePaid-Signature header.")
        if not self.webhook_secret:
            raise WebhookVerificationError("HEPAID_WEBHOOK_SECRET is not set on the server.")

        timestamp, signatures = self._parse_signature(signature)
        now = int(self.clock())
        if abs(now - timestamp) > SIGNATURE_TOLERANCE_SECONDS:
            raise WebhookVerificationError("Webhook timestamp is too old.")

        signed = str(timestamp).encode() + b"." + raw_body
        expected = hmac.new(
            self.webhook_secret.encode(), signed, hashlib.sha256
        ).hexdigest()
        if not any(hmac.compare_digest(expected, value) for value in signatures):
            raise WebhookVerificationError("Webhook signature does not match.")

        try:
            payload = json.loads(raw_body)
        except (ValueError, TypeError):
            raise WebhookVerificationError("Webhook body is not valid JSON.")
        if not isinstance(payload, dict) or not payload.get("id") or not payload.get("type"):
            raise WebhookVerificationError("Webhook body is missing an id or type.")

        return ProviderEvent(
            event_id=str(payload["id"]),
            event_type=str(payload["type"]),
            data=payload.get("data") or {},
            mode=payload.get("mode"),
        )

    @staticmethod
    def _parse_signature(header):
        timestamp = None
        signatures = []
        for part in header.split(","):
            key, _, value = part.strip().partition("=")
            if key == "t":
                try:
                    timestamp = int(value)
                except ValueError:
                    raise WebhookVerificationError("Webhook timestamp is not a number.")
            elif key == "v1" and value:
                signatures.append(value)
        if timestamp is None or not signatures:
            raise WebhookVerificationError("Webhook signature header is malformed.")
        return timestamp, signatures
