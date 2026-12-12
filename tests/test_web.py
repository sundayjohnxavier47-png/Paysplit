from models import Beneficiary, Disbursement, Rule, User, Wallet, db, utcnow
from services import ledger
from services.ports import ProviderError, ResolvedAccount


def register_and_login(client, email="b@b.com", password="longenough1", full_name="Ada Obi"):
    client.post(
        "/register",
        data={"email": email, "password": password, "full_name": full_name},
    )
    # Registration sends a verification email. Tests skip the inbox and mark
    # the address verified so they can reach the dashboard.
    user = User.query.filter_by(email=email).one()
    user.email_verified_at = utcnow()
    db.session.commit()
    return client.post("/login", data={"email": email, "password": password})


def login_as(client, user):
    return client.post(
        "/login", data={"email": user.email, "password": "longenough1"}
    )


def test_health(client):
    assert client.get("/health").get_json() == {"status": "ok"}


def test_dashboard_requires_login(client):
    response = client.get("/dashboard")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_short_password_is_rejected(client):
    response = client.post(
        "/register", data={"email": "a@a.com", "password": "1234", "full_name": "A"}
    )
    assert b"at least 8 characters" in response.data
    assert User.query.count() == 0


def test_full_name_is_required(client):
    response = client.post(
        "/register", data={"email": "a@a.com", "password": "longenough1", "full_name": " "}
    )
    assert b"full name" in response.data
    assert User.query.count() == 0


def test_signup_login_and_dashboard(client):
    response = register_and_login(client)
    assert response.status_code == 302
    assert "/dashboard" in response.headers["Location"]
    assert client.get("/dashboard").status_code == 200


def test_wrong_password_is_refused(client):
    client.post(
        "/register",
        data={"email": "b@b.com", "password": "longenough1", "full_name": "Ada"},
    )
    response = client.post(
        "/login", data={"email": "b@b.com", "password": "wrongwrong"}
    )
    assert b"Wrong email or password" in response.data


def test_logout_must_be_post(client):
    assert client.get("/logout").status_code == 405


# ---------- wallets ----------

def test_wallet_can_be_created_and_duplicates_are_rejected(client):
    register_and_login(client)

    response = client.post(
        "/wallets", data={"name": "Rent", "target_amount": "240000"},
        follow_redirects=True,
    )
    assert b"Rent" in response.data
    assert Wallet.query.filter_by(name="Rent").count() == 1

    response = client.post(
        "/wallets", data={"name": "Rent", "target_amount": ""}, follow_redirects=True
    )
    assert b"already have a wallet" in response.data


def test_wallet_with_a_rule_cannot_be_deleted(client, make_user, make_wallet, make_rule):
    user = make_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet)
    login_as(client, user)

    response = client.post(
        "/wallets/{}/delete".format(wallet.id), follow_redirects=True
    )

    assert b"cannot be deleted" in response.data
    assert Wallet.query.filter_by(id=wallet.id).first() is not None


# ---------- beneficiaries ----------

def test_beneficiary_is_verified_then_saved(client, fake_provider):
    register_and_login(client)

    response = client.post(
        "/beneficiaries",
        data={"name": "Mother", "bank_code": "058", "account_number": "0123456789"},
        follow_redirects=True,
    )

    assert b"verified and saved" in response.data
    beneficiary = Beneficiary.query.one()
    assert beneficiary.account_name == "ADA OBI"
    assert beneficiary.bank_name == "GTBank"


def test_beneficiary_without_a_name_enquiry_match_is_not_saved(client, fake_provider):
    fake_provider.resolved = ResolvedAccount(
        bank_code="058", bank_name="GTBank",
        account_number="0123456789", account_name="",
    )
    register_and_login(client)

    response = client.post(
        "/beneficiaries",
        data={"name": "Mother", "bank_code": "058", "account_number": "0123456789"},
        follow_redirects=True,
    )

    assert b"no account name" in response.data
    assert Beneficiary.query.count() == 0


def test_beneficiary_provider_refusal_is_shown(client, fake_provider):
    fake_provider.resolve_account = lambda **kwargs: (_ for _ in ()).throw(
        ProviderError("No account matches that bank code and account number.")
    )
    register_and_login(client)

    response = client.post(
        "/beneficiaries",
        data={"name": "Mother", "bank_code": "058", "account_number": "0123456789"},
        follow_redirects=True,
    )

    assert b"could not verify" in response.data
    assert Beneficiary.query.count() == 0


def test_bank_list_failure_does_not_break_the_page(client, fake_provider):
    fake_provider.bank_error = ProviderError("Banks are unavailable.")
    register_and_login(client)

    response = client.get("/beneficiaries")

    assert response.status_code == 200
    assert b"could not be loaded" in response.data


# ---------- rules ----------

def test_rule_can_be_created_and_paused(client, make_user, make_wallet):
    user = make_user()
    wallet = make_wallet(user)
    login_as(client, user)

    response = client.post(
        "/rules/new",
        data={
            "destination": "wallet:{}".format(wallet.id),
            "split_type": "fixed",
            "value": "1000",
            "priority": "10",
            "active": "on",
        },
        follow_redirects=True,
    )

    assert b"Rule added" in response.data
    rule = Rule.query.one()
    assert rule.active is True

    client.post("/rules/{}/toggle".format(rule.id), follow_redirects=True)
    assert Rule.query.one().active is False


def test_over_allocated_rule_is_rejected(client, make_user, make_wallet):
    user = make_user(income=10_000_000)
    wallet = make_wallet(user)
    login_as(client, user)

    response = client.post(
        "/rules/new",
        data={
            "destination": "wallet:{}".format(wallet.id),
            "split_type": "fixed",
            "value": "150000",
            "priority": "10",
            "active": "on",
        },
        follow_redirects=True,
    )

    assert b"more than your expected income" in response.data
    assert Rule.query.count() == 0


def test_user_cannot_touch_another_users_data(client, make_user, make_wallet, make_rule):
    owner = make_user(email="owner@t.com")
    wallet = make_wallet(owner)
    rule = make_rule(owner, wallet=wallet)

    register_and_login(client)

    assert client.get("/wallets/{}/edit".format(wallet.id)).status_code == 404
    assert client.post("/wallets/{}/delete".format(wallet.id)).status_code == 404
    assert client.get("/rules/{}/edit".format(rule.id)).status_code == 404
    assert client.post("/rules/{}/toggle".format(rule.id)).status_code == 404
    assert client.post("/rules/{}/delete".format(rule.id)).status_code == 404


# ---------- manual split ----------

def test_manual_split_needs_the_password(
    client, ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    make_rule(user, wallet=make_wallet(user), value=2_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    login_as(client, user)

    response = client.post(
        "/split", data={"password": "wrong"}, follow_redirects=True
    )

    assert b"Wrong password" in response.data
    assert Disbursement.query.count() == 0


def test_manual_split_runs_once(
    client, ready_user, make_wallet, make_rule, fake_provider
):
    user = ready_user()
    wallet = make_wallet(user)
    make_rule(user, wallet=wallet, value=2_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    login_as(client, user)

    first = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )
    second = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )

    assert b"Split for" in first.data
    assert b"already run" in second.data
    assert Disbursement.query.count() == 1
    assert ledger.wallet_balance(wallet) == 2_000_000


def test_manual_split_is_blocked_without_kyc(
    client, make_user, make_wallet, make_rule, fake_provider
):
    user = make_user()
    make_rule(user, wallet=make_wallet(user), value=2_000_000)
    ledger.record_pay_in(user.id, "va_tx_1", 10_000_000, "Salary")
    login_as(client, user)

    response = client.post(
        "/split", data={"password": "longenough1"}, follow_redirects=True
    )

    assert b"Finish identity verification" in response.data
    assert Disbursement.query.count() == 0


# ---------- security ----------

def test_cron_endpoints_need_the_secret_token(client):
    assert client.post("/internal/run-due-splits").status_code == 404
    assert client.post("/internal/reconcile").status_code == 404

    headers = {"X-Cron-Token": "test-cron-token"}
    assert client.post("/internal/run-due-splits", headers=headers).status_code == 200
    assert client.post("/internal/reconcile", headers=headers).status_code == 200


def test_cron_endpoint_works_even_with_csrf_on(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    response = client.post(
        "/internal/run-due-splits", headers={"X-Cron-Token": "test-cron-token"}
    )
    assert response.status_code == 200


def test_webhook_route_is_csrf_exempt(app, client, fake_provider):
    app.config["WTF_CSRF_ENABLED"] = True
    response = client.post("/webhooks/hepaid", data=b"{}")
    assert response.status_code == 200


def test_forms_contain_a_csrf_token(client):
    assert b'name="csrf_token"' in client.get("/login").data


def test_posting_without_a_csrf_token_is_rejected(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    response = client.post(
        "/register",
        data={"email": "x@x.com", "password": "longenough1", "full_name": "X"},
    )
    assert response.status_code == 302
    assert response.headers["Location"] == "/"
    assert User.query.count() == 0


def test_security_headers_are_sent(client):
    headers = client.get("/health").headers
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_a_csp_header_is_sent(client):
    policy = client.get("/health").headers["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    # Scripts must carry a per-request nonce, not the blanket 'unsafe-inline'.
    assert "script-src 'self' 'nonce-" in policy
    assert "script-src 'self' 'unsafe-inline'" not in policy


def test_the_csp_nonce_matches_the_script_tags(client):
    import re

    response = client.get("/login")
    header = response.headers["Content-Security-Policy"]
    nonce = re.search(r"script-src 'self' 'nonce-([^']+)'", header).group(1)
    assert nonce
    # Every <script> tag in the page must carry the same nonce the header allows.
    tags = re.findall(r"<script[^>]*>", response.get_data(as_text=True))
    assert tags, "expected at least one script tag"
    for tag in tags:
        assert 'nonce="{}"'.format(nonce) in tag, tag
    assert "onsubmit=" not in response.get_data(as_text=True)


def test_the_csp_nonce_is_different_on_every_request(client):
    import re

    def nonce_of(path):
        header = client.get(path).headers["Content-Security-Policy"]
        return re.search(r"'nonce-([^']+)'", header).group(1)

    first = nonce_of("/login")
    second = nonce_of("/login")
    assert first and second and first != second


def test_session_is_time_limited(client, make_user):
    import datetime
    from flask import session

    user = make_user(email="life@t.com")
    login_as(client, user)
    with client.session_transaction() as current:
        # Flask stores the expiry on the session cookie, not the dict, so check
        # the app configured a permanent lifetime instead.
        assert current.permanent is True
    assert client.application.config["PERMANENT_SESSION_LIFETIME"] == datetime.timedelta(days=14)


def test_malformed_email_is_rejected_on_signup(client):
    response = client.post(
        "/register",
        data={"email": "not-an-email", "password": "longenough1", "full_name": "A"},
    )
    assert b"valid email" in response.data
    assert User.query.count() == 0


def test_an_oversized_upload_gets_a_friendly_message(client, app, make_user):
    # Send more than MAX_CONTENT_LENGTH bytes of body. Flask refuses it when the
    # view reads the form, and the 413 handler should flash a readable message.
    app.config["PROPAGATE_EXCEPTIONS"] = False
    user = make_user(email="big@t.com")
    login_as(client, user)
    big = b"x" * (app.config["MAX_CONTENT_LENGTH"] + 1)

    response = client.post("/kyc", data=big, content_type="application/octet-stream")

    assert response.status_code == 303
    assert response.headers["Location"].endswith("/kyc")
    follow = client.get("/kyc")
    assert b"too large" in follow.data


def test_an_oversized_webhook_body_gets_a_plain_413(client, app):
    app.config["PROPAGATE_EXCEPTIONS"] = False
    big = b"x" * (app.config["MAX_CONTENT_LENGTH"] + 1)

    response = client.post(
        "/webhooks/hepaid", data=big, content_type="application/octet-stream"
    )

    # A provider gets a status code to retry on, not an HTML redirect.
    assert response.status_code == 413
    assert response.get_json() == {"error": "payload too large"}
