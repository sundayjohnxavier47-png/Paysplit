"""Tests for the ZeptoMail HTTPS mailer.

No network is used: a fake session records the request and returns a canned
response, the same way the provider adapters are tested.
"""

import requests

from services.mailer import (
    MailDeliveryError,
    MailNotConfigured,
    ZeptoMailApiMailer,
)


class FakeResponse:
    def __init__(self, ok=True, status_code=201):
        self.ok = ok
        self.status_code = status_code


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


def test_api_mailer_sends_the_expected_request():
    session = FakeSession()
    mailer = ZeptoMailApiMailer(
        token="send-token", sender="no-reply@talentnation.ai", session=session
    )

    mailer.send("ada@example.com", "Verify your email", "Open this link")

    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["url"] == "https://api.zeptomail.com/v1.1/email"
    assert call["headers"]["Authorization"] == "Zoho-enczapikey send-token"
    assert call["json"]["from"]["address"] == "no-reply@talentnation.ai"
    assert call["json"]["to"][0]["email_address"]["address"] == "ada@example.com"
    assert call["json"]["subject"] == "Verify your email"
    assert call["json"]["textbody"] == "Open this link"
    assert call["timeout"] == 20


def test_api_mailer_refuses_to_send_without_a_token():
    mailer = ZeptoMailApiMailer(token="", sender="no-reply@talentnation.ai")

    try:
        mailer.send("ada@example.com", "Subject", "Body")
    except MailNotConfigured:
        pass
    else:
        raise AssertionError("expected MailNotConfigured")


def test_api_mailer_reports_an_http_refusal():
    mailer = ZeptoMailApiMailer(
        token="send-token",
        sender="no-reply@talentnation.ai",
        session=FakeSession(FakeResponse(ok=False, status_code=401)),
    )

    try:
        mailer.send("ada@example.com", "Subject", "Body")
    except MailDeliveryError as exc:
        assert "401" in str(exc)
    else:
        raise AssertionError("expected MailDeliveryError")


def test_api_mailer_reports_a_network_error():
    mailer = ZeptoMailApiMailer(
        token="send-token",
        sender="no-reply@talentnation.ai",
        session=FakeSession(error=requests.Timeout("too slow")),
    )

    try:
        mailer.send("ada@example.com", "Subject", "Body")
    except MailDeliveryError as exc:
        assert "Timeout" in str(exc)
    else:
        raise AssertionError("expected MailDeliveryError")
