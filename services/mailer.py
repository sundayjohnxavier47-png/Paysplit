"""Small SMTP mailer used for verification and notification emails."""

import smtplib
from email.message import EmailMessage


class MailNotConfigured(Exception):
    """SMTP settings are missing, so nothing was sent."""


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
