from models import LedgerEntry, Rule, User

OWNER_RULE = dict(
    label="Mother", destination_type="external", split_type="fixed",
    value=10_000_000, bank_code="057", account_number="1000000001",
)


def register_and_login(client, email="b@b.com", password="longenough1"):
    client.post("/register", data={"email": email, "password": password})
    return client.post("/login", data={"email": email, "password": password})


# logs in a real user and gives them an income and one savings rule, ready to split
def logged_in_user_with_savings_rule(client):
    register_and_login(client)
    user = User.query.filter_by(email="b@b.com").one()
    user.monthly_income = 10_000_000
    user.rules.append(Rule(label="Savings", destination_type="savings", split_type="percent", value=10))
    from models import db
    db.session.commit()
    return user


def test_health(client):
    assert client.get("/health").get_json() == {"status": "ok"}


def test_dashboard_requires_login(client):
    response = client.get("/dashboard")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_short_password_is_rejected(client):
    response = client.post("/register", data={"email": "a@a.com", "password": "1234"})
    assert b"at least 8 characters" in response.data
    assert User.query.count() == 0


def test_signup_login_and_dashboard(client):
    response = register_and_login(client)
    assert response.status_code == 302
    assert "/dashboard" in response.headers["Location"]
    assert client.get("/dashboard").status_code == 200


def test_wrong_password_is_refused(client):
    client.post("/register", data={"email": "b@b.com", "password": "longenough1"})
    response = client.post("/login", data={"email": "b@b.com", "password": "wrongwrong"})
    assert b"Wrong email or password" in response.data


def test_user_cannot_touch_another_users_rule(client, make_user):
    owner = make_user([OWNER_RULE], email="owner@t.com")
    rule_id = owner.rules[0].id

    register_and_login(client)  # a different person
    assert client.get("/rules/{}/edit".format(rule_id)).status_code == 404
    assert client.post("/rules/{}/delete".format(rule_id)).status_code == 404


def test_logout_must_be_post(client):
    assert client.get("/logout").status_code == 405


def test_cron_endpoint_needs_the_secret_token(client):
    assert client.post("/internal/run-due-splits").status_code == 404
    assert client.post("/internal/run-due-splits", headers={"X-Cron-Token": "wrong"}).status_code == 404
    ok = client.post("/internal/run-due-splits", headers={"X-Cron-Token": "test-cron-token"})
    assert ok.status_code == 200


# ---------- password needed to run a split ----------

def test_split_with_wrong_password_pays_nothing(client):
    logged_in_user_with_savings_rule(client)

    response = client.post("/split", data={"password": "not-my-password"}, follow_redirects=True)

    assert b"Wrong password" in response.data
    assert LedgerEntry.query.count() == 0


def test_split_with_missing_password_pays_nothing(client):
    logged_in_user_with_savings_rule(client)

    client.post("/split", data={})

    assert LedgerEntry.query.count() == 0


def test_split_with_correct_password_pays(client):
    logged_in_user_with_savings_rule(client)

    client.post("/split", data={"password": "longenough1"})

    assert LedgerEntry.query.count() == 1
    assert LedgerEntry.query.one().status == "completed"


# ---------- security ----------

def test_forms_contain_a_csrf_token(client):
    assert b'name="csrf_token"' in client.get("/login").data


def test_posting_without_a_csrf_token_is_rejected(app, client):
    app.config["WTF_CSRF_ENABLED"] = True  # tests normally switch it off
    response = client.post("/register", data={"email": "x@x.com", "password": "longenough1"})
    assert response.status_code == 302
    assert response.headers["Location"] == "/"
    assert User.query.count() == 0


def test_cron_endpoint_works_even_with_csrf_on(app, client):
    # the daily job has no form, so it uses its own secret token instead
    app.config["WTF_CSRF_ENABLED"] = True
    ok = client.post("/internal/run-due-splits", headers={"X-Cron-Token": "test-cron-token"})
    assert ok.status_code == 200


def test_security_headers_are_sent(client):
    headers = client.get("/health").headers
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"