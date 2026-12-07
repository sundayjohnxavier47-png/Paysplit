from flask import Flask, render_template

app = Flask(__name__)


# "/" is the home page URL
@app.route("/")
def home():
    return render_template("home.html", app_name="PaySplit")


# returns JSON; hosting platforms use a route like this to check the app is alive
@app.route("/health")
def health():
    return {"status": "ok"}