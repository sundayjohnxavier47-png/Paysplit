"""Tests for the Brevo HTTPS mailer.

No network is used: a fake session records the request and returns a canned
response, the same way the provider adapters are tested.
"""

import requests

from services.mailer import BrevoMailer, MailDeliveryError, MailNotConfigured


class FakeResponse:
    def __init__(self, ok=True, status_code=201, payload=None):
        self.ok = ok
        self.status_code = status_code
        self._payload = payload if payload is not None else {"messageId": "<abc@brevo>"}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response or FakeResponse()
        self.error = error
        self.calls = []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append(
            {"url": url, "json": json, "headers": headers, "timeout": timeout}
        )
        if self.error:
            raise self.error
        return self.response


def test_brevo_mailer_sends_the_expected_request():
    session = FakeSession()
    mailer = BrevoMailer(
        api_key="xkeysib-test-key",
        sender="no-reply@talentnation.ai",
        session=session,
    )

    mailer.send("ada@example.com", "Verify your email", "Open this link")

    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["url"] == "https://api.brevo.com/v3/smtp/email"
    assert call["headers"]["api-key"] == "xkeysib-test-key"
    assert call["json"]["sender"] == {
        "name": "PaySplit",
        "email": "no-reply@talentnation.ai",
    }
    assert call["json"]["to"] == [{"email": "ada@example.com"}]
    assert call["json"]["subject"] == "Verify your email"
    assert call["json"]["textContent"] == "Open this link"
    assert call["timeout"] == 20


def test_brevo_mailer_refuses_to_send_without_a_key():
    mailer = BrevoMailer(api_key="", sender="no-reply@talentnation.ai")

    try:
        mailer.send("ada@example.com", "Subject", "Body")
    except MailNotConfigured:
        pass
    else:
        raise AssertionError("expected MailNotConfigured")


def test_brevo_mailer_reports_an_http_refusal_without_leaking_the_key():
    mailer = BrevoMailer(
        api_key="xkeysib-secret",
        sender="no-reply@talentnation.ai",
        session=FakeSession(
            FakeResponse(ok=False, status_code=401, payload={"code": "unauthorized"})
        ),
    )

    try:
        mailer.send("ada@example.com", "Subject", "Body")
    except MailDeliveryError as exc:
        message = str(exc)
        assert "401" in message
        assert "unauthorized" in message
        assert "xkeysib-secret" not in message
    else:
        raise AssertionError("expected MailDeliveryError")


def test_brevo_mailer_reports_a_network_error():
    mailer = BrevoMailer(
        api_key="xkeysib-secret",
        sender="no-reply@talentnation.ai",
        session=FakeSession(error=requests.Timeout("too slow")),
    )

    try:
        mailer.send("ada@example.com", "Subject", "Body")
    except MailDeliveryError as exc:
        assert "Timeout" in str(exc)
        assert "xkeysib-secret" not in str(exc)
    else:
        raise AssertionError("expected MailDeliveryError")


def test_brevo_error_code_survives_a_non_json_body():
    response = FakeResponse(ok=False, status_code=500, payload=ValueError("not json"))

    message = BrevoMailer._error_code(response)

    assert message == ""
