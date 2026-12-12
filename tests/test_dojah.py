import requests
import pytest

from services.ports import ProviderError, ProviderUnavailable
from services.providers.dojah import DojahVerificationProvider

APP_ID = "app_test"
SECRET = "secret_test"
BASE = "https://sandbox.dojah.test"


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


def provider_with(*responses):
    session = FakeSession(responses)
    provider = DojahVerificationProvider(APP_ID, SECRET, BASE, session=session)
    return provider, session


def liveness(live=True):
    return FakeResponse(
        200,
        {"entity": {"liveness": {"liveness_check": live, "liveness_probability": 98}}},
    )


def verify(match=True, confidence=99.5):
    return FakeResponse(
        200,
        {
            "entity": {
                "bvn": "2*****234567",
                "selfie_verification": {
                    "match": match,
                    "confidence_value": confidence,
                },
            }
        },
    )


def test_approved_identity_sends_raw_key_and_runs_both_checks():
    provider, session = provider_with(liveness(True), verify(True))

    result = provider.start_kyc(
        id_type="bvn", id_number="22222222222", selfie_image="BASE64IMAGE"
    )

    assert result.status == "approved"
    assert result.reference.startswith("dojah_")
    assert len(session.calls) == 2

    first = session.calls[0]
    assert first["method"] == "POST"
    assert first["url"] == BASE + "/api/v1/ml/liveness"
    assert first["headers"]["Authorization"] == SECRET  # no Bearer prefix
    assert first["headers"]["AppId"] == APP_ID
    assert first["json"] == {"image": "BASE64IMAGE"}

    second = session.calls[1]
    assert second["url"] == BASE + "/api/v1/kyc/bvn/verify"
    assert second["json"]["bvn"] == "22222222222"
    assert second["json"]["selfie_image"] == "BASE64IMAGE"
    assert second["json"]["threshold"] == 90


def test_nin_uses_the_nin_endpoint():
    provider, session = provider_with(liveness(True), verify(True))

    result = provider.start_kyc(
        id_type="nin", id_number="70123456789", selfie_image="BASE64IMAGE"
    )

    assert result.status == "approved"
    assert session.calls[1]["url"] == BASE + "/api/v1/kyc/nin/verify"
    assert session.calls[1]["json"]["nin"] == "70123456789"


def test_failed_liveness_is_rejected_without_calling_identity():
    provider, session = provider_with(liveness(False))

    result = provider.start_kyc(
        id_type="bvn", id_number="22222222222", selfie_image="BASE64IMAGE"
    )

    assert result.status == "rejected"
    assert "Liveness" in result.message
    assert len(session.calls) == 1


def test_face_mismatch_is_rejected():
    provider, _ = provider_with(liveness(True), verify(False))

    result = provider.start_kyc(
        id_type="bvn", id_number="22222222222", selfie_image="BASE64IMAGE"
    )

    assert result.status == "rejected"
    assert "did not match" in result.message


def test_missing_credentials_is_a_provider_error():
    provider = DojahVerificationProvider("", "", BASE, session=FakeSession([]))

    with pytest.raises(ProviderError, match="DOJAH_APP_ID"):
        provider.start_kyc(
            id_type="bvn", id_number="22222222222", selfie_image="BASE64IMAGE"
        )


def test_network_error_is_an_unknown_outcome():
    provider, _ = provider_with(requests.ConnectionError("boom"))

    with pytest.raises(ProviderUnavailable):
        provider.start_kyc(
            id_type="bvn", id_number="22222222222", selfie_image="BASE64IMAGE"
        )


def test_rate_limit_is_an_unknown_outcome():
    provider, _ = provider_with(FakeResponse(429, {"error": "slow down"}))

    with pytest.raises(ProviderUnavailable):
        provider.start_kyc(
            id_type="bvn", id_number="22222222222", selfie_image="BASE64IMAGE"
        )


def test_bad_identity_number_is_refused_before_any_call():
    provider, session = provider_with()

    with pytest.raises(ProviderError, match="11 digits"):
        provider.start_kyc(id_type="bvn", id_number="123", selfie_image="BASE64IMAGE")

    assert session.calls == []
