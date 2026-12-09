import hmac
import os

import click
from flask import Flask, abort, flash, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect

import auth
import dashboard
from config import Config
from models import db
from services.money import naira, plain_naira
from services.scheduler import run_due_splits, start_scheduler

# adds a secret token to every form, and rejects any POST that doesn't carry it
csrf = CSRFProtect()


# the "app factory": builds and returns a fully configured app
def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    # the token stays valid as long as the login session does, so a form left open for hours still works
    app.config["WTF_CSRF_TIME_LIMIT"] = None

    # refuse to start in production with the public development key
    if os.environ.get("PRODUCTION") == "1" and app.config["SECRET_KEY"] == "dev-only-change-me":
        raise RuntimeError("Set SECRET_KEY before running in production.")

    db.init_app(app)
    csrf.init_app(app)

    # makes {{ amount | naira }} available in every template
    app.jinja_env.filters["naira"] = naira
    app.jinja_env.filters["plain_naira"] = plain_naira

    app.register_blueprint(auth.bp)
    app.register_blueprint(dashboard.bp)

    # a missing or wrong token means the form is stale or forged: send the user back safely
    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        flash("That form expired or was not valid. Please try again.")
        return redirect(url_for("home"))

    # tells browsers not to guess file types, not to show our pages inside other sites' frames,
    # and not to leak full page addresses to other websites
    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @app.route("/")
    def home():
        return render_template("home.html", app_name="PaySplit")

    @app.route("/health")
    def health():
        return {"status": "ok"}

    # called once a day by a GitHub Actions job; protected by a secret token instead of a form token
    @app.route("/internal/run-due-splits", methods=["POST"])
    @csrf.exempt
    def cron_run_due_splits():
        token = app.config["CRON_TOKEN"]
        sent = request.headers.get("X-Cron-Token", "")
        # compare_digest stops attackers learning the token from tiny timing differences;
        # a wrong or missing token gets a 404 so the URL looks like it doesn't exist
        if not token or not hmac.compare_digest(token.encode(), sent.encode()):
            abort(404)
        results = run_due_splits()
        return {"users_with_activity": len(results)}

    # starts the background timer on the first web request, so shell and CLI commands don't start it
    @app.before_request
    def ensure_scheduler():
        if app.config["SCHEDULER_ENABLED"]:
            start_scheduler(app)

    # run from the terminal: flask --app app run-due-splits
    @app.cli.command("run-due-splits")
    def run_due_splits_command():
        """Pay every user whose pay day has arrived and who has not been fully paid this month."""
        results = run_due_splits()
        if not results:
            click.echo("Nothing due.")
        for email, made, moved, problems in results:
            click.echo("{}: {} payments, {}, {} with problems".format(email, made, naira(moved), problems))

    with app.app_context():
        db.create_all()

    return app