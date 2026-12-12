import hashlib
import hmac
import json

import pytest
import requests

from services.ports import ProviderError, ProviderUnavailable, WebhookVerificationError
from services.providers.hepaid import HePaidPaymentProvider
from services.status import normalise_account_status, normalise_transfer_status

SECRET = "hp_test_sk_fake"
BASE_URL = "https://hepaid.test/v1"
WEBHOOK_SECRET = "whsec_test"


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload
        self.ok = 200 <= status_code < 400

    def json(self):
        if self.payload is None:
            raise ValueError("no json")
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def envelope(data):
    return {"success": True, "data": data, "error": None}


def provider_with(*responses):
    session = FakeSession(responses)
    return HePaidPaymentProvider(SECRET, BASE_URL, WEBHOOK_SECRET, session=session), session


def test_create_collection_account_sends_identity_and_stable_idempotency_key():
    provider, session = provider_with(
        FakeResponse(
            200,
            envelope(
                {
                    "id": "va_123",
                    "reference": "paysplit_user_1",
                    "status": "Active",
                    "accountName": "Ada Obi",
                    "accounts": [
                        {
                            "bankCode": "50515",
                            "bankName": "Moniepoint",
                            "accountNumber": "6254727989",
                            "accountName": "Ada Obi",
                        }
                    ],
                }
            ),
        )
    )

    result = provider.create_collection_account(
        reference="paysplit_user_1",
        customer_email="ada@example.com",
        customer_name="Ada Obi",
        external_id=1,
        identity_type="bvn",
        identity_number="22222222222",
    )

    call = session.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == BASE_URL + "/virtual-accounts"
    assert call["headers"]["Authorization"] == "Bearer " + SECRET
    assert call["headers"]["Idempotency-Key"] == "va_paysplit_user_1"
    assert call["json"]["identity"] == {"type": "Bvn", "number": "22222222222"}
    assert call["json"]["customer"]["externalId"] == "1"
    assert result.status == "active"
    assert result.provider_id == "va_123"
    assert result.accounts[0].account_number == "6254727989"


def test_transfer_maps_provider_status_and_sends_the_idempotency_key():
    provider, session = provider_with(
        FakeResponse(
            200,
            envelope(
                {
                    "id": "trf_1",
                    "reference": "paysplit_disb_1",
                    "status": "Succeeded",
                    "fee": 2500,
                }
            ),
        )
    )

    result = provider.transfer(
        reference="paysplit_disb_1",
        amount=500_000,
        bank_code="058",
        bank_name="GTBank",
        account_number="0123456789",
        account_name="ADA OBI",
        narration="PaySplit: Mother",
        idempotency_key="disb_1",
    )

    call = session.calls[0]
    assert call["headers"]["Idempotency-Key"] == "disb_1"
    assert call["json"]["amount"] == 500_000
    assert call["json"]["recipient"]["accountName"] == "ADA OBI"
    assert result.status == "success"
    assert result.fee == 2500


def test_a_clear_refusal_is_a_provider_error():
    provider, _ = provider_with(
        FakeResponse(
            422,
            {
                "success": False,
                "data": None,
                "error": {
                    "code": "insufficient_balance",
                    "message": "Not enough balance.",
                },
            },
        )
    )

    with pytest.raises(ProviderError) as raised:
        provider.transfer(
            reference="r1", amount=100, bank_code="058", bank_name="GTBank",
            account_number="0123456789", account_name="ADA OBI",
            narration="Test", idempotency_key="k1",
        )
    assert raised.value.code == "insufficient_balance"


def test_a_server_error_is_an_unknown_outcome():
    provider, _ = provider_with(FakeResponse(500, None))
    with pytest.raises(ProviderUnavailable):
        provider.list_banks()


def test_a_network_error_is_an_unknown_outcome():
    provider, _ = provider_with(requests.ConnectionError("boom"))
    with pytest.raises(ProviderUnavailable):
        provider.list_banks()


def test_provider_statuses_are_normalised():
    assert normalise_transfer_status("Pending") == "pending"
    assert normalise_transfer_status("Processing") == "pending"
    assert normalise_transfer_status("Succeeded") == "success"
    assert normalise_transfer_status("Failed") == "failed"
    assert normalise_transfer_status("Reversed") == "reversed"
    assert normalise_account_status("Active") == "active"
    assert normalise_account_status("Pending") == "pending"
    assert normalise_account_status("Deallocated") == "failed"


# ---------- webhook signature ----------

def sign(secret, timestamp, body):
    return hmac.new(
        secret.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256
    ).hexdigest()


def webhook_provider(timestamp_now=1000):
    return HePaidPaymentProvider(
        SECRET, BASE_URL, WEBHOOK_SECRET, clock=lambda: timestamp_now
    )


def test_valid_webhook_signature_is_accepted():
    body = json.dumps(
        {"id": "evt_1", "type": "virtual_account.credited", "mode": "Test", "data": {"x": 1}}
    ).encode()
    timestamp = 1000
    headers = {
        "HePaid-Signature": "t={},v1={}".format(
            timestamp, sign(WEBHOOK_SECRET, timestamp, body)
        )
    }

    event = webhook_provider().handle_webhook(headers, body)

    assert event.event_id == "evt_1"
    assert event.event_type == "virtual_account.credited"
    assert event.data == {"x": 1}


def test_wrong_webhook_signature_is_rejected():
    body = b'{"id": "evt_1", "type": "ping", "data": {}}'
    headers = {"HePaid-Signature": "t=1000,v1=" + "0" * 64}

    with pytest.raises(WebhookVerificationError):
        webhook_provider().handle_webhook(headers, body)


def test_old_webhook_timestamp_is_rejected():
    body = b'{"id": "evt_1", "type": "ping", "data": {}}'
    headers = {
        "HePaid-Signature": "t=1000,v1={}".format(
            sign(WEBHOOK_SECRET, 1000, body)
        )
    }

    with pytest.raises(WebhookVerificationError, match="too old"):
        webhook_provider(timestamp_now=2000).handle_webhook(headers, body)


def test_missing_webhook_secret_is_rejected():
    provider = HePaidPaymentProvider(SECRET, BASE_URL, "", clock=lambda: 1000)
    headers = {"HePaid-Signature": "t=1000,v1=abc"}

    with pytest.raises(WebhookVerificationError, match="not set"):
        provider.handle_webhook(headers, b"{}")
