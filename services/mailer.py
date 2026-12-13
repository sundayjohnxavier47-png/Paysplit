"""Email delivery.

Two transports:

* `SmtpMailer` — plain SMTP. Useful locally, but many hosts (including
  Render) block outbound SMTP ports, so it cannot be relied on in production.
* `ZeptoMailApiMailer` — ZeptoMail's HTTPS API. This works anywhere an HTTPS
  request works, and it is what the deployed app uses.

Both expose the same `send(to, subject, body)` method, so the rest of the app
does not know or care which one it was given.
"""

import smtplib
from email.message import EmailMessage

import requests


class MailNotConfigured(Exception):
    """Settings are missing, so nothing was sent."""


class MailDeliveryError(Exception):
    """The provider accepted the request but refused the message."""


class SmtpMailer:
    def __init__(self, host, port, username, password, sender, timeout=20):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.sender = sender
        self.timeout = timeout

    def send(self, to, subject, body):
        if not (self.host and self.sender and self.password):
            raise MailNotConfigured(
                "SMTP_HOST, SMTP_FROM and SMTP_PASSWORD must be set to send email."
            )

        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)

        if self.port == 465:
            server = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout)
        else:
            server = smtplib.SMTP(self.host, self.port, timeout=self.timeout)

        try:
            if self.port != 465:
                server.starttls()
            if self.username:
                # ZeptoMail uses the literal username "emailapikey" and the
                # SMTP token as the password.
                server.login(self.username, self.password)
            server.send_message(message)
        finally:
            try:
                server.quit()
            except Exception:
                pass


class ZeptoMailApiMailer:
    """Send email through ZeptoMail's HTTPS API (no SMTP ports involved)."""

    def __init__(
        self,
        token,
        sender,
        sender_name="PaySplit",
        url="https://api.zeptomail.com/v1.1/email",
        timeout=20,
        session=None,
    ):
        self.token = token
        self.sender = sender
        self.sender_name = sender_name
        self.url = url
        self.timeout = timeout
        self.session = session or requests.Session()

    def send(self, to, subject, body):
        if not (self.token and self.sender):
            raise MailNotConfigured(
                "ZEPTOMAIL_API_TOKEN and SMTP_FROM must be set to send email."
            )

        payload = {
            "from": {"address": self.sender, "name": self.sender_name},
            "to": [{"email_address": {"address": to}}],
            "subject": subject,
            "textbody": body,
        }
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            # ZeptoMail's API uses the "Zoho-enczapikey" prefix, not Bearer.
            "Authorization": "Zoho-enczapikey " + self.token,
        }

        try:
            response = self.session.post(
                self.url, json=payload, headers=headers, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise MailDeliveryError(
                "Could not reach the email API ({}).".format(exc.__class__.__name__)
            )

        if not response.ok:
            raise MailDeliveryError(
                "The email API refused the message (HTTP {}).".format(response.status_code)
            )
