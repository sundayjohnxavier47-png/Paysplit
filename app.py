from flask import Flask, render_template
from models import db

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///paysplit.db"

db.init_app(app)

# create the tables if they don't exist yet
with app.app_context():
    db.create_all()


@app.route("/")
def home():
    return render_template("home.html", app_name="PaySplit")


@app.route("/health")
def health():
    return {"status": "ok"}