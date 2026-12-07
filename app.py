import click
from flask import Flask, render_template

import auth
import dashboard
from config import Config
from models import db
from services.money import naira, plain_naira
from services.scheduler import run_due_splits, start_scheduler


# the "app factory": builds and returns a fully configured app
def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)

    # makes {{ amount | naira }} available in every template
    app.jinja_env.filters["naira"] = naira
    app.jinja_env.filters["plain_naira"] = plain_naira

    app.register_blueprint(auth.bp)
    app.register_blueprint(dashboard.bp)

    @app.route("/")
    def home():
        return render_template("home.html", app_name="PaySplit")

    @app.route("/health")
    def health():
        return {"status": "ok"}

    # starts the background timer on the first web request, so shell and CLI commands don't start it
    @app.before_request
    def ensure_scheduler():
        if app.config["SCHEDULER_ENABLED"]:
            start_scheduler(app)

    # run from the terminal: flask --app app run-due-splits
    @app.cli.command("run-due-splits")
    def run_due_splits_command():
        """Pay every user whose pay day has arrived and who has not been paid this month."""
        results = run_due_splits()
        if not results:
            click.echo("Nothing due.")
        for email, made, moved in results:
            click.echo("{}: {} payments, {}".format(email, made, naira(moved)))

    with app.app_context():
        db.create_all()

    return app