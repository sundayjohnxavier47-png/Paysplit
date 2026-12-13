import os
from datetime import timedelta

from dotenv import load_dotenv

# Reads .env (kept out of Git) into environment variables. On the host, real
# environment variables are already set and win over the file.
load_dotenv()

HEPAID_TEST_URL = "https://hepaid-be-dev-14573850302.europe-west1.run.app/v1"


def _database_url():
    url = os.environ.get("DATABASE_URL", "sqlite:///paysplit.db")
    # Hosts hand out "postgres://" or "postgresql://", but the installed driver is
    # psycopg2, so name it explicitly or SQLAlchemy looks for psycopg 3.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix):]
    return url


class Config:
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    # Signs the login cookie. Must be set on the host.
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")

    # Background timer. Tests and CLI-only work set this to 0.
    SCHEDULER_ENABLED = os.environ.get("SCHEDULER_ENABLED", "1") == "1"

    # HePaid payments sandbox. An empty key keeps the app bootable locally but
    # every provider call fails with a clear message.
    HEPAID_SECRET_KEY = os.environ.get("HEPAID_SECRET_KEY", "")
    HEPAID_BASE_URL = os.environ.get("HEPAID_BASE_URL", HEPAID_TEST_URL)
    HEPAID_WEBHOOK_SECRET = os.environ.get("HEPAID_WEBHOOK_SECRET", "")

    # Dojah KYC sandbox. The secret key goes in the Authorization header as-is
    # (no "Bearer" prefix).
    DOJAH_BASE_URL = os.environ.get("DOJAH_BASE_URL", "https://sandbox.dojah.io")
    DOJAH_APP_ID = os.environ.get("DOJAH_APP_ID", "")
    DOJAH_SECRET_KEY = os.environ.get("DOJAH_PRIVATE_KEY", "")
    DOJAH_PUBLIC_KEY = os.environ.get("DOJAH_PUBLIC_KEY", "")

    # Email. ZeptoMail's HTTPS API is used when a Send Mail Token is set,
    # because hosts such as Render block outbound SMTP ports. SMTP stays as the
    # local-development fallback.
    SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.zeptomail.com")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "emailapikey")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_FROM = os.environ.get("SMTP_FROM", "")
    ZEPTOMAIL_API_TOKEN = os.environ.get("ZEPTOMAIL_API_TOKEN", "")
    ZEPTOMAIL_API_URL = os.environ.get(
        "ZEPTOMAIL_API_URL", "https://api.zeptomail.com/v1.1/email"
    )

    # Brevo (formerly Sendinblue). When this key is set it takes priority over
    # ZeptoMail and SMTP, so transactional email runs over HTTPS on Render.
    BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "")
    BREVO_SENDER_EMAIL = os.environ.get("BREVO_SENDER_EMAIL", os.environ.get("SMTP_FROM", ""))
    BREVO_SENDER_NAME = os.environ.get("BREVO_SENDER_NAME", "PaySplit")
    BREVO_API_URL = os.environ.get(
        "BREVO_API_URL", "https://api.brevo.com/v3/smtp/email"
    )

    # Secret for the token-protected daily job URL. Empty disables the URL.
    CRON_TOKEN = os.environ.get("CRON_TOKEN", "")

    # Login cookie hardening: hidden from JavaScript, not sent on cross-site
    # POSTs, and only sent over HTTPS in production.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("PRODUCTION") == "1"

    # A stale browser session should not stay logged in forever.
    PERMANENT_SESSION_LIFETIME = timedelta(days=14)

    # Flask refuses a request body larger than this before reading it. The KYC
    # page also caps the selfie at 5 MB; this is the outer guard.
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024
