import hmac
import os
import secrets

import click
from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix
from sqlalchemy import text

import auth
import dashboard
import kyc
import setup as setup_routes
import webhooks
from config import Config
from models import User, db
from services.mailer import SmtpMailer, ZeptoMailApiMailer
from services.money import naira, plain_naira
from services.notifications import unread_count
from services.providers.demo import DemoPaymentProvider, DemoVerificationProvider
from services.providers.dojah import DojahVerificationProvider
from services.providers.hepaid import HePaidPaymentProvider
from services.rate_limit import RateLimiter
from services.reconciliation import run_reconciliation
from services.scheduler import run_due_splits, start_scheduler

# Adds a secret token to every form and rejects a POST that does not carry it.
csrf = CSRFProtect()


def _use_demo(setting, *, has_credentials):
    """Decide between a real provider and the labelled demo mode.

    setting is "1" (force demo), "0" (force real) or "auto" (real only when
    credentials exist).
    """
    if setting in ("1", "true", "yes", "on"):
        return True
    if setting in ("0", "false", "no", "off"):
        return False
    return not has_credentials


def create_app():
    """The app factory: builds and returns a fully configured Flask app."""
    app = Flask(__name__)
    app.config.from_object(Config)

    # Render (and most hosts) put a proxy in front of the app. Without this,
    # every visitor looks like the same internal address, so one person's failed
    # logins could rate-limit everyone. ProxyFix uses the forwarding headers.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    # A form stays valid for as long as the login session does.
    app.config["WTF_CSRF_TIME_LIMIT"] = None

    if os.environ.get("PRODUCTION") == "1" and app.config["SECRET_KEY"] == "dev-only-change-me":
        raise RuntimeError("Set SECRET_KEY before running in production.")

    db.init_app(app)
    csrf.init_app(app)

    # Composition root: this is the only place that chooses a provider.
    # Business logic receives it as an object, so it never imports a provider.
    payments_demo = _use_demo(
        app.config["DEMO_PAYMENTS"], has_credentials=bool(app.config["HEPAID_SECRET_KEY"])
    )
    kyc_demo = _use_demo(
        app.config["DEMO_KYC"],
        has_credentials=bool(
            app.config["DOJAH_APP_ID"] and app.config["DOJAH_SECRET_KEY"]
        ),
    )
    app.config["PAYMENTS_MODE"] = "demo" if payments_demo else "real"
    app.config["KYC_MODE"] = "demo" if kyc_demo else "real"

    if payments_demo:
        app.extensions["payment_provider"] = DemoPaymentProvider()
    else:
        app.extensions["payment_provider"] = HePaidPaymentProvider(
            secret_key=app.config["HEPAID_SECRET_KEY"],
            base_url=app.config["HEPAID_BASE_URL"],
            webhook_secret=app.config["HEPAID_WEBHOOK_SECRET"],
        )

    if kyc_demo:
        app.extensions["verification_provider"] = DemoVerificationProvider()
    else:
        app.extensions["verification_provider"] = DojahVerificationProvider(
            app_id=app.config["DOJAH_APP_ID"],
            secret_key=app.config["DOJAH_SECRET_KEY"],
            base_url=app.config["DOJAH_BASE_URL"],
        )
    # Email transport: ZeptoMail SMTP by default. The HTTPS API is used only
    # when ZEPTOMAIL_API_TOKEN is set, for hosts that block SMTP ports.
    if app.config["ZEPTOMAIL_API_TOKEN"]:
        app.extensions["mailer"] = ZeptoMailApiMailer(
            token=app.config["ZEPTOMAIL_API_TOKEN"],
            sender=app.config["SMTP_FROM"],
            url=app.config["ZEPTOMAIL_API_URL"],
        )
    else:
        app.extensions["mailer"] = SmtpMailer(
            host=app.config["SMTP_HOST"],
            port=app.config["SMTP_PORT"],
            username=app.config["SMTP_USERNAME"],
            password=app.config["SMTP_PASSWORD"],
            sender=app.config["SMTP_FROM"],
        )
    app.extensions["rate_limiter"] = RateLimiter()

    app.jinja_env.filters["naira"] = naira
    app.jinja_env.filters["plain_naira"] = plain_naira

    @app.before_request
    def issue_csp_nonce():
        # A fresh random value per request. Templates put it on their <script>
        # tags, and the CSP allows only scripts carrying it, so an injected
        # inline script cannot run.
        g.csp_nonce = secrets.token_urlsafe(16)

    @app.context_processor
    def inject_csp_nonce():
        return {"csp_nonce": g.get("csp_nonce", "")}

    @app.context_processor
    def inject_unread_notifications():
        if "user_id" in session:
            return {"unread_notifications": unread_count(session["user_id"])}
        return {"unread_notifications": 0}

    @app.context_processor
    def inject_run_modes():
        # Every template can show whether money and KYC are real or simulated.
        data = {
            "payments_mode": app.config["PAYMENTS_MODE"],
            "kyc_mode": app.config["KYC_MODE"],
            "demo_mode": app.config["PAYMENTS_MODE"] == "demo"
            or app.config["KYC_MODE"] == "demo",
        }
        if "user_id" in session:
            user = db.session.get(User, session["user_id"])
            data["current_email_verified"] = bool(
                user and user.email_verified_at is not None
            )
        return data

    app.register_blueprint(auth.bp)
    app.register_blueprint(dashboard.bp)
    app.register_blueprint(kyc.bp)
    app.register_blueprint(setup_routes.bp)
    app.register_blueprint(webhooks.bp)
    # Provider webhooks have no form, so they cannot carry a CSRF token.
    csrf.exempt(webhooks.bp)

    @app.errorhandler(CSRFError)
    def handle_csrf_error(_error):
        flash("That form expired or was not valid. Please try again.")
        return redirect(url_for("home"))

    @app.errorhandler(413)
    def handle_too_large(_error):
        # The body is capped before it is read. Say so in the app's own words
        # rather than showing a bare error page. Redirect to a known page, never
        # to the Referer header, which a client controls.
        if request.path.startswith("/webhooks/"):
            # A provider caller wants a status code, not an HTML redirect.
            return jsonify({"error": "payload too large"}), 413
        flash("That upload is too large. A selfie must be smaller than 5 MB.")
        if "user_id" in session:
            return redirect(url_for("kyc.index")), 303
        return redirect(url_for("home")), 303

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # The app loads no external scripts, styles or images. Scripts need the
        # per-request nonce, so only the app's own tags run; an injected inline
        # script has no nonce and is refused. Style attributes on the progress
        # bars still need `unsafe-inline`; that is weaker, but styles cannot
        # read data or call the API the way a script can.
        nonce = g.get("csp_nonce", "")
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'nonce-{}'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'"
        ).format(nonce)
        return response

    @app.route("/")
    def home():
        return render_template("home.html", app_name="PaySplit")

    @app.route("/health")
    def health():
        # A health check that only says "ok" without touching the database can
        # hide a broken deploy, so try one tiny query.
        try:
            db.session.execute(text("SELECT 1"))
            return {"status": "ok"}
        except Exception:
            return {"status": "error"}, 503

    def require_cron_token():
        token = app.config["CRON_TOKEN"]
        sent = request.headers.get("X-Cron-Token", "")
        # Compare in constant time; a wrong token gets a 404 so the URL looks
        # like it does not exist.
        if not token or not hmac.compare_digest(token.encode(), sent.encode()):
            abort(404)

    @app.route("/internal/run-due-splits", methods=["POST"])
    @csrf.exempt
    def cron_run_due_splits():
        require_cron_token()
        results = run_due_splits()
        return {"users_with_activity": len(results)}

    @app.route("/internal/reconcile", methods=["POST"])
    @csrf.exempt
    def cron_reconcile():
        require_cron_token()
        result = run_reconciliation(app.extensions["payment_provider"])
        return {
            "transfers": result["transfers"],
            "collection_accounts": result["collection_accounts"],
            "mismatches": len(result["mismatches"]),
        }

    @app.before_request
    def ensure_scheduler():
        # Start the timer on the first web request, not during CLI commands.
        if app.config["SCHEDULER_ENABLED"]:
            start_scheduler(app)

    @app.cli.command("run-due-splits")
    def run_due_splits_command():
        """Pay every user whose pay day has arrived and who has money waiting."""
        results = run_due_splits()
        if not results:
            click.echo("Nothing due.")
        for email, made, moved, problems in results:
            click.echo(
                "{}: {} payments, {}, {} with problems".format(
                    email, made, naira(moved), problems
                )
            )

    @app.cli.command("reconcile")
    def reconcile_command():
        """Ask the provider about pending transfers and print any mismatches."""
        result = run_reconciliation(app.extensions["payment_provider"])
        click.echo("Transfers checked: {checked}, resolved: {resolved}".format(
            **result["transfers"]
        ))
        click.echo("Collection accounts checked: {checked}, changed: {changed}".format(
            **result["collection_accounts"]
        ))
        if not result["mismatches"]:
            click.echo("No mismatches.")
        for mismatch in result["mismatches"]:
            click.echo("MISMATCH: " + mismatch)

    with app.app_context():
        db.create_all()

    return app
