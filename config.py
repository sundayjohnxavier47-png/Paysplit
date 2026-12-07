import os


class Config:
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///paysplit.db")
    # signs the login cookie so it can't be forged; the real value is set on the host when we deploy
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")