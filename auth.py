from functools import wraps
import re

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from models import User, db, utcnow
from services import audit, tokens
from services.mailer import MailNotConfigured
from services.notifications import notify

bp = Blueprint("auth", __name__)

# Deliberately simple: one @, a dot in the domain, no spaces. The email is also
# clamped to the column width. Full RFC validation is not the goal; a bad
# address left unvalidated here would only make a bounce later.
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _valid_email(value):
    return bool(value) and len(value) <= 120 and EMAIL_PATTERN.match(value) is not None


def _start_session(user):
    """Create a fresh, time-limited login session."""
    session.clear()
    session.permanent = True
    session["user_id"] = user.id

# Pages an unverified user is still allowed to open.
ALLOWED_UNVERIFIED = {
    "auth.verify_email_notice",
    "auth.resend_verification",
    "auth.verify_email",
    "auth.logout",
}


def current_user():
    return db.session.get(User, session["user_id"])


def login_required(view):
    """Only let a logged-in, email-verified user open this page."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session or db.session.get(User, session["user_id"]) is None:
            session.clear()
            flash("Please log in first.")
            return redirect(url_for("auth.login"))

        user = current_user()
        if (
            user.email_verified_at is None
            and request.endpoint not in ALLOWED_UNVERIFIED
        ):
            flash("Please verify your email address first.")
            return redirect(url_for("auth.verify_email_notice"))
        return view(*args, **kwargs)

    return wrapped


def _rate_limited(action, limit, window_seconds):
    key = "{}:{}".format(action, request.remote_addr or "unknown")
    if not current_app.extensions["rate_limiter"].allow(key, limit, window_seconds):
        flash("Too many attempts. Please wait a few minutes and try again.")
        return True
    return False


def _send_email(to, subject, body):
    """Return True if the message was handed to SMTP."""
    try:
        current_app.extensions["mailer"].send(to, subject, body)
        return True
    except MailNotConfigured:
        current_app.logger.error("Email not sent: SMTP is not configured.")
        return False
    except Exception:
        current_app.logger.exception("Email send failed")
        return False


def _send_verification(user):
    token = tokens.issue(user, tokens.VERIFY_EMAIL, 24)
    link = url_for("auth.verify_email", token=token, _external=True)
    body = (
        "Hi {},\n\n"
        "Verify your PaySplit email by opening this link:\n\n"
        "{}\n\n"
        "The link expires in 24 hours. If you did not sign up, ignore this email.\n"
    ).format(user.full_name or "there", link)
    return _send_email(user.email, "Verify your PaySplit email", body)


def _send_password_reset(user):
    token = tokens.issue(user, tokens.RESET_PASSWORD, 1)
    link = url_for("auth.reset_password", token=token, _external=True)
    body = (
        "Hi {},\n\n"
        "Reset your PaySplit password by opening this link:\n\n"
        "{}\n\n"
        "The link expires in 1 hour. If you did not ask for this, ignore this email.\n"
    ).format(user.full_name or "there", link)
    return _send_email(user.email, "Reset your PaySplit password", body)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        if _rate_limited("register", 5, 3600):
            return render_template("register.html")

        email = request.form.get("email", "").strip().lower()
        full_name = request.form.get("full_name", "").strip()
        password = request.form.get("password", "")

        if not full_name:
            flash("Enter your full name.")
        elif not _valid_email(email):
            flash("Enter a valid email address.")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.")
        elif User.query.filter_by(email=email).first():
            flash("That email is already registered.")
        else:
            user = User(
                email=email,
                full_name=full_name,
                password_hash=generate_password_hash(password),
            )
            db.session.add(user)
            db.session.commit()
            audit.log(user, "account_created", detail="email sign-up")

            sent = _send_verification(user)
            _start_session(user)
            if sent:
                flash("Account created. Check your email for the verification link.")
            else:
                flash(
                    "Account created, but the verification email could not be sent. "
                    "Ask the administrator to configure SMTP, then resend it."
                )
            return redirect(url_for("auth.verify_email_notice"))
    return render_template("register.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if _rate_limited("login", 10, 300):
            return render_template("login.html")

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password_hash, password):
            _start_session(user)
            audit.log(user, "login", detail="password login")
            notify(
                user,
                "login",
                "New login to PaySplit",
                "Your PaySplit account was just logged into from {}.".format(
                    request.remote_addr or "an unknown address"
                ),
                link="/notifications",
                email=True,
            )
            if user.email_verified_at is None:
                flash("Please verify your email address first.")
                return redirect(url_for("auth.verify_email_notice"))
            return redirect(url_for("dashboard.index"))
        # Same message for both failures so attackers cannot learn which emails exist.
        flash("Wrong email or password.")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("home"))


@bp.route("/verify-email")
@login_required
def verify_email_notice():
    user = current_user()
    if user.email_verified_at is not None:
        return redirect(url_for("dashboard.index"))
    return render_template("verify_notice.html", user=user)


@bp.route("/verify-email/confirm/<token>")
def verify_email(token):
    row = tokens.consume(token, tokens.VERIFY_EMAIL)
    if row is None:
        return render_template(
            "verify_result.html",
            ok=False,
            message="That verification link is invalid, used or expired.",
        ), 400

    user = db.session.get(User, row.user_id)
    user.email_verified_at = utcnow()
    db.session.commit()
    audit.log(user, "email_verified")
    notify(
        user,
        "email_verified",
        "Email verified",
        "Your email address is verified. You can now use the dashboard.",
        link="/dashboard",
        dedupe_key="email_verified:{}".format(user.id),
    )

    return render_template(
        "verify_result.html",
        ok=True,
        message="Your email is verified. You can now use the dashboard.",
    )


@bp.route("/verify-email/resend", methods=["POST"])
@login_required
def resend_verification():
    if _rate_limited("resend_verification", 3, 3600):
        return redirect(url_for("auth.verify_email_notice"))

    user = current_user()
    if user.email_verified_at is not None:
        flash("Your email is already verified.")
        return redirect(url_for("dashboard.index"))

    if _send_verification(user):
        flash("A new verification link has been sent.")
    else:
        flash("The email could not be sent. Ask the administrator to configure SMTP.")
    return redirect(url_for("auth.verify_email_notice"))


@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        if _rate_limited("forgot_password", 5, 3600):
            return render_template("forgot_password.html")

        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if user is not None:
            _send_password_reset(user)
        # Always the same answer, so this page cannot be used to discover accounts.
        flash("If that email is registered, a password reset link has been sent.")
        return redirect(url_for("auth.login"))
    return render_template("forgot_password.html")


@bp.route("/settings")
@login_required
def settings():
    user = current_user()
    from services import ledger

    return render_template(
        "settings.html",
        user=user,
        kyc=user.kyc,
        account=user.collection_account,
        collection=ledger.collection_balance(user.id),
        wallet_count=len(user.wallets),
        rule_count=len(user.rules),
        beneficiary_count=len(user.beneficiaries),
        email_verified=user.email_verified_at is not None,
    )


@bp.route("/settings/profile", methods=["POST"])
@login_required
def update_profile():
    user = current_user()
    full_name = request.form.get("full_name", "").strip()
    if not full_name:
        flash("Enter your full name.")
        return redirect(url_for("auth.settings"))
    if len(full_name) > 120:
        flash("Your name is too long (120 characters at most).")
        return redirect(url_for("auth.settings"))

    user.full_name = full_name
    db.session.commit()
    audit.log(user, "profile_updated", "user", user.id)
    flash("Profile saved.")
    return redirect(url_for("auth.settings"))


@bp.route("/settings/password", methods=["POST"])
@login_required
def change_password():
    user = current_user()
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if _rate_limited("change_password", 5, 900):
        return redirect(url_for("auth.settings"))
    if not check_password_hash(user.password_hash, current_password):
        flash("Your current password is not correct.")
    elif len(new_password) < 8:
        flash("The new password must be at least 8 characters.")
    elif new_password != confirm_password:
        flash("The two new passwords do not match.")
    elif new_password == current_password:
        flash("Choose a new password that is different from your current one.")
    else:
        user.password_hash = generate_password_hash(new_password)
        db.session.commit()
        audit.log(user, "password_changed", "user", user.id)
        notify(
            user,
            "password_changed",
            "Password changed",
            "Your PaySplit password was changed. If this was not you, reset it now.",
            link="/settings",
            email=True,
        )
        flash("Password changed.")
    return redirect(url_for("auth.settings"))


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if request.method == "POST":
        password = request.form.get("password", "")
        if len(password) < 8:
            flash("Password must be at least 8 characters.")
            return render_template("reset_password.html", token=token)

        row = tokens.consume(token, tokens.RESET_PASSWORD)
        if row is None:
            return render_template(
                "verify_result.html",
                ok=False,
                message="That reset link is invalid, used or expired.",
            ), 400

        user = db.session.get(User, row.user_id)
        user.password_hash = generate_password_hash(password)
        db.session.commit()
        audit.log(user, "password_reset")
        flash("Password changed. Please log in.")
        return redirect(url_for("auth.login"))

    return render_template("reset_password.html", token=token)
