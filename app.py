import os
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

from models import db, User, Rule

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///paysplit.db"
# signs the login cookie so it can't be forged; the real value is set on the host when we deploy
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")

db.init_app(app)

with app.app_context():
    db.create_all()


# ---------- helpers ----------

# display only: turns kobo (integer) into a readable naira string
@app.template_filter("naira")
def naira(kobo):
    return "₦{:,.2f}".format(kobo / 100)


# display only: plain number for pre-filling form inputs
@app.template_filter("plain_naira")
def plain_naira(kobo):
    return "{:.2f}".format(kobo / 100)


def current_user():
    return db.session.get(User, session["user_id"])


# wraps a page so only logged-in users can open it
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session or db.session.get(User, session["user_id"]) is None:
            session.clear()
            flash("Please log in first.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# Decimal avoids float rounding errors; returns None if the text isn't a real number
def parse_decimal(text):
    try:
        number = Decimal((text or "").strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


# how many kobo a rule takes out of a given income
def rule_amount(rule, income):
    if rule.split_type == "percent":
        return income * rule.value // 100
    return rule.value


# total kobo taken by all of a user's rules, optionally ignoring one rule (used when editing it)
def total_allocated(user, income, skip_rule_id=None):
    return sum(rule_amount(r, income) for r in user.rules if r.id != skip_rule_id)


# checks the rule form and returns (clean_data, None) or (None, error_message)
def parse_rule_form(user, form, skip_rule_id=None):
    label = form.get("label", "").strip()
    destination_type = form.get("destination_type", "")
    split_type = form.get("split_type", "")
    bank_code = form.get("bank_code", "").strip()
    account_number = form.get("account_number", "").strip()
    raw = parse_decimal(form.get("value", ""))

    if user.monthly_income <= 0:
        return None, "Set your monthly income first."
    if not label:
        return None, "Give the rule a name."
    if destination_type not in ("savings", "external"):
        return None, "Choose where the money goes."
    if split_type not in ("fixed", "percent"):
        return None, "Choose fixed amount or percent."
    if raw is None or raw <= 0:
        return None, "Enter an amount greater than zero."

    if split_type == "percent":
        if raw != int(raw) or not 1 <= raw <= 100:
            return None, "Percent must be a whole number from 1 to 100."
        value = int(raw)
    else:
        if raw * 100 != int(raw * 100):
            return None, "Amount can have at most 2 decimal places."
        value = int(raw * 100)  # naira to kobo

    if destination_type == "external":
        if not bank_code:
            return None, "Enter the recipient's bank code."
        if not (account_number.isdigit() and len(account_number) == 10):
            return None, "Account number must be exactly 10 digits."
    else:
        bank_code = None
        account_number = None

    candidate = value if split_type == "fixed" else user.monthly_income * value // 100
    total = total_allocated(user, user.monthly_income, skip_rule_id) + candidate
    if total > user.monthly_income:
        return None, "Your rules would add up to {} which is more than your income of {}.".format(
            naira(total), naira(user.monthly_income)
        )

    return {
        "label": label,
        "destination_type": destination_type,
        "split_type": split_type,
        "value": value,
        "bank_code": bank_code,
        "account_number": account_number,
    }, None


# turns a saved rule back into form values so the edit page can pre-fill them
def rule_to_form(rule):
    return {
        "label": rule.label,
        "destination_type": rule.destination_type,
        "split_type": rule.split_type,
        "value": plain_naira(rule.value) if rule.split_type == "fixed" else str(rule.value),
        "bank_code": rule.bank_code or "",
        "account_number": rule.account_number or "",
    }


# ---------- public pages ----------

@app.route("/")
def home():
    return render_template("home.html", app_name="PaySplit")


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if len(password) < 8:
            flash("Password must be at least 8 characters.")
        elif User.query.filter_by(email=email).first():
            flash("That email is already registered.")
        else:
            # never store the real password, only a one-way hash of it
            user = User(email=email, password_hash=generate_password_hash(password))
            db.session.add(user)
            db.session.commit()
            flash("Account created. Please log in.")
            return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password_hash, password):
            session.clear()
            session["user_id"] = user.id
            return redirect(url_for("dashboard"))
        # same message for both failures so attackers can't learn which emails exist
        flash("Wrong email or password.")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("home"))


# ---------- private pages ----------

@app.route("/dashboard")
@login_required
def dashboard():
    user = current_user()
    rules = [(r, rule_amount(r, user.monthly_income)) for r in user.rules]
    allocated = sum(amount for _, amount in rules)
    return render_template(
        "dashboard.html",
        user=user,
        rules=rules,
        allocated=allocated,
        remaining=user.monthly_income - allocated,
    )


@app.route("/income", methods=["POST"])
@login_required
def update_income():
    user = current_user()
    income = parse_decimal(request.form.get("monthly_income", ""))
    pay_day_raw = parse_decimal(request.form.get("pay_day", ""))

    if income is None or income <= 0 or income * 100 != int(income * 100):
        flash("Enter a valid monthly income (at most 2 decimal places).")
        return redirect(url_for("dashboard"))
    if pay_day_raw is None or pay_day_raw != int(pay_day_raw) or not 1 <= pay_day_raw <= 28:
        flash("Pay day must be a whole number from 1 to 28.")
        return redirect(url_for("dashboard"))

    income_kobo = int(income * 100)
    # a lower income must not break rules the user already saved
    if total_allocated(user, income_kobo) > income_kobo:
        flash("Your existing rules add up to more than that income. Edit your rules first.")
        return redirect(url_for("dashboard"))

    user.monthly_income = income_kobo
    user.pay_day = int(pay_day_raw)
    db.session.commit()
    flash("Income saved.")
    return redirect(url_for("dashboard"))


@app.route("/rules/new", methods=["GET", "POST"])
@login_required
def new_rule():
    user = current_user()
    if request.method == "POST":
        data, error = parse_rule_form(user, request.form)
        if error:
            flash(error)
        else:
            db.session.add(Rule(user_id=user.id, **data))
            db.session.commit()
            flash("Rule added.")
            return redirect(url_for("dashboard"))
    values = request.form if request.method == "POST" else {}
    return render_template("rule_form.html", rule=None, values=values)


@app.route("/rules/<int:rule_id>/edit", methods=["GET", "POST"])
@login_required
def edit_rule(rule_id):
    user = current_user()
    # only finds the rule if it belongs to the logged-in user, otherwise 404
    rule = Rule.query.filter_by(id=rule_id, user_id=user.id).first_or_404()
    if request.method == "POST":
        data, error = parse_rule_form(user, request.form, skip_rule_id=rule.id)
        if error:
            flash(error)
        else:
            for key, val in data.items():
                setattr(rule, key, val)
            db.session.commit()
            flash("Rule updated.")
            return redirect(url_for("dashboard"))
        values = request.form
    else:
        values = rule_to_form(rule)
    return render_template("rule_form.html", rule=rule, values=values)


@app.route("/rules/<int:rule_id>/delete", methods=["POST"])
@login_required
def delete_rule(rule_id):
    user = current_user()
    rule = Rule.query.filter_by(id=rule_id, user_id=user.id).first_or_404()
    db.session.delete(rule)
    db.session.commit()
    flash("Rule deleted.")
    return redirect(url_for("dashboard"))