from flask import Flask, render_template

import auth
import dashboard
from config import Config
from models import db
from services.money import naira, plain_naira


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

    with app.app_context():
        db.create_all()

    return app