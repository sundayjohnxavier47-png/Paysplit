"""Send one real test email through the configured transport.

Usage:
    python scripts/email_check.py you@example.com

It uses the same `app.extensions["mailer"]` the web app uses, so a success here
means the deployed configuration can send too. It never prints the API key or
any other secret.
"""

import os
import sys

# Running `python scripts/email_check.py` puts scripts/ on the path, not the
# project root, so add the root before importing the app modules.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config  # noqa: E402
from app import create_app  # noqa: E402


def main():
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        print("usage: python scripts/email_check.py you@example.com")
        return 1

    to = sys.argv[1]
    app = create_app()
    mailer = app.extensions["mailer"]
    transport = mailer.__class__.__name__

    print("Transport: " + transport)
    print("Sender:    " + (Config.BREVO_SENDER_EMAIL or Config.SMTP_FROM or "(not set)"))
    print("Recipient: " + to)

    try:
        with app.app_context():
            mailer.send(
                to,
                "PaySplit email test",
                "If you can read this, PaySplit can send transactional email.",
            )
    except Exception as exc:
        # The message is designed not to contain secrets. Show its type too.
        print("FAILED: {}: {}".format(exc.__class__.__name__, exc))
        return 1

    print("OK: the provider accepted the message. Check the inbox and the")
    print("provider's transactional log for the final delivery status.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
