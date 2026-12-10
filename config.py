import os

from dotenv import load_dotenv

# reads the .env file (kept out of Git) into environment variables
load_dotenv()


def _database_url():
    url = os.environ.get("DATABASE_URL", "sqlite:///paysplit.db")
    # hosts hand out "postgres://" or "postgresql://", but the driver we installed is psycopg2,
    # so we name it explicitly (newer SQLAlchemy would otherwise look for psycopg 3 and crash)
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg2://" + url[len(prefix):]
    return url


class Config:
    SQLALCHEMY_DATABASE_URI = _database_url()
    # checks a database connection is alive before using it (free databases restart sometimes)
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    # signs the login cookie so it can't be forged; the real value is set on the host
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    # set SCHEDULER_ENABLED=0 to turn the background timer off
    SCHEDULER_ENABLED = os.environ.get("SCHEDULER_ENABLED", "1") == "1"
    # test key while building; swapped for a live key only after Paystack approves the business
    PAYSTACK_SECRET_KEY = os.environ.get("PAYSTACK_SECRET_KEY", "")
    # "paystack" sends real Paystack transfers; "simulate" records bank payments as simulated
    # (used while the Paystack account is a starter business that is not allowed to send payouts)
    PAYMENT_MODE = os.environ.get("PAYMENT_MODE", "paystack")
    # secret that lets the daily job trigger payments; empty means that URL is switched off
    CRON_TOKEN = os.environ.get("CRON_TOKEN", "")

    # login cookie hardening: hidden from JavaScript, not sent on cross-site POSTs,
    # and only sent over HTTPS when running in production
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("PRODUCTION") == "1"