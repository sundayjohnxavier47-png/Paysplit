import re
from urllib.parse import urlparse

from models import User


def register(client, email="new@example.com", password="longenough1"):
    return client.post(
        "/register",
        data={"email": email, "password": password, "full_name": "New Person"},
    )


def link_path(email_body):
    link = re.search(r"https?://\S+", email_body).group(0).rstrip(".")
    return urlparse(link).path


def test_registration_works_without_waiting_for_email(client, fake_mailer):
    response = register(client)

    assert response.status_code == 302
    assert "/dashboard" in response.headers["Location"]
    assert len(fake_mailer.sent) == 1

    user = User.query.filter_by(email="new@example.com").one()
    assert user.email_verified_at is None

    # Verification is a reminder, not a gate.
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert b"not verified" in dashboard.data


def test_the_verification_link_unlocks_the_dashboard(client, fake_mailer):
    register(client)
    path = link_path(fake_mailer.sent[0]["body"])

    response = client.get(path)

    assert response.status_code == 200
    assert b"verified" in response.data
    user = User.query.filter_by(email="new@example.com").one()
    assert user.email_verified_at is not None
    assert client.get("/dashboard").status_code == 200


def test_a_used_link_is_rejected(client, fake_mailer):
    register(client)
    path = link_path(fake_mailer.sent[0]["body"])

    assert client.get(path).status_code == 200
    assert client.get(path).status_code == 400


def test_an_invalid_link_is_rejected(client):
    assert client.get("/verify-email/confirm/not-a-real-token").status_code == 400


def test_resending_invalidates_the_old_link(client, fake_mailer):
    register(client)
    old_path = link_path(fake_mailer.sent[0]["body"])

    client.post("/verify-email/resend")

    assert len(fake_mailer.sent) == 2
    new_path = link_path(fake_mailer.sent[1]["body"])
    assert client.get(old_path).status_code == 400
    assert client.get(new_path).status_code == 200


def test_password_reset_flow(client, make_user, fake_mailer):
    make_user(email="reset@example.com", password="longenough1")

    response = client.post("/forgot-password", data={"email": "reset@example.com"})
    assert response.status_code == 302
    assert len(fake_mailer.sent) == 1

    path = link_path(fake_mailer.sent[0]["body"])
    response = client.post(path, data={"password": "newpassword123"})
    assert response.status_code == 302

    old = client.post(
        "/login", data={"email": "reset@example.com", "password": "longenough1"}
    )
    assert b"Wrong email or password" in old.data

    new = client.post(
        "/login", data={"email": "reset@example.com", "password": "newpassword123"}
    )
    assert new.status_code == 302
    assert "/dashboard" in new.headers["Location"]


def test_unknown_email_gets_the_same_answer_and_no_email(client, fake_mailer):
    response = client.post(
        "/forgot-password", data={"email": "nobody@example.com"},
        follow_redirects=True,
    )

    assert b"If that email is registered" in response.data
    assert fake_mailer.sent == []


def test_invalid_reset_token_is_rejected(client):
    response = client.post(
        "/reset-password/not-a-real-token", data={"password": "newpassword123"}
    )
    assert response.status_code == 400


def test_login_is_rate_limited(client, make_user):
    make_user(email="rate@example.com")

    for _ in range(10):
        client.post(
            "/login", data={"email": "rate@example.com", "password": "wrong"}
        )

    response = client.post(
        "/login", data={"email": "rate@example.com", "password": "wrong"},
        follow_redirects=True,
    )
    assert b"Too many attempts" in response.data
