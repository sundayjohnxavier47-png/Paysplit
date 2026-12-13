"""Email delivery over ZeptoMail SMTP.

Configuration comes only from environment variables:

    SMTP_HOST      smtp.zeptomail.com
    SMTP_PORT      587 (STARTTLS) or 465 (implicit TLS)
    SMTP_USERNAME  emailapikey
    SMTP_PASSWORD  the SMTP token from ZeptoMail
    SMTP_FROM      a verified sender on the talentnation.ai domain

Port 587 upgrades the connection with STARTTLS before authenticating, so the
password and message never travel in clear text. Port 465 connects with TLS
from the first byte.

A second transport, `ZeptoMailApiMailer`, uses the same ZeptoMail account over
HTTPS. It exists because some hosts block outbound SMTP ports; the app only
uses it when `ZEPTOMAIL_API_TOKEN` is set.
"""

import smtplib
import ssl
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

        # validate the server certificate; never fall back to unverified TLS
        context = ssl.create_default_context()

        if self.port == 465:
            server = smtplib.SMTP_SSL(
                self.host, self.port, timeout=self.timeout, context=context
            )
        else:
            server = smtplib.SMTP(self.host, self.port, timeout=self.timeout)

        try:
            server.ehlo()
            if self.port != 465:
                # Port 587: upgrade to TLS before sending credentials.
                server.starttls(context=context)
                server.ehlo()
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
