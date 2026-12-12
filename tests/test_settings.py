"""Tests for the settings page: plan, profile and password changes."""

from werkzeug.security import check_password_hash, generate_password_hash

from models import User, db
from tests.test_web import login_as


def test_settings_requires_login(client):
    response = client.get("/settings")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_settings_page_shows_the_plan_and_profile(client, make_user):
    user = make_user(email="s@t.com", full_name="Ada Obi")
    login_as(client, user)

    response = client.get("/settings")

    assert response.status_code == 200
    assert b"Salary plan" in response.data
    assert b"Change password" in response.data
    assert b"Ada Obi" in response.data


def test_plan_can_be_updated_from_settings(client, make_user):
    user = make_user(income=10_000_000, pay_day=25)
    login_as(client, user)

    response = client.post(
        "/plan",
        data={"expected_income": "80000.00", "pay_day": "5"},
        follow_redirects=True,
    )

    assert b"Plan saved" in response.data
    db.session.refresh(user)
    assert user.expected_income == 8_000_000
    assert user.pay_day == 5


def test_profile_name_can_be_changed(client, make_user):
    user = make_user(email="p@t.com", full_name="Old Name")
    login_as(client, user)

    response = client.post(
        "/settings/profile", data={"full_name": "New Name"}, follow_redirects=True
    )

    assert b"Profile saved" in response.data
    db.session.refresh(user)
    assert user.full_name == "New Name"


def test_empty_profile_name_is_rejected(client, make_user):
    user = make_user(email="p2@t.com", full_name="Old Name")
    login_as(client, user)

    response = client.post(
        "/settings/profile", data={"full_name": "  "}, follow_redirects=True
    )

    assert b"Enter your full name" in response.data
    db.session.refresh(user)
    assert user.full_name == "Old Name"


def test_password_can_be_changed(client, make_user):
    user = make_user(email="pw@t.com", password="longenough1")
    login_as(client, user)

    response = client.post(
        "/settings/password",
        data={
            "current_password": "longenough1",
            "new_password": "brandnewpass",
            "confirm_password": "brandnewpass",
        },
        follow_redirects=True,
    )

    assert b"Password changed" in response.data
    db.session.refresh(user)
    assert check_password_hash(user.password_hash, "brandnewpass")


def test_wrong_current_password_is_refused(client, make_user):
    user = make_user(email="pw2@t.com", password="longenough1")
    login_as(client, user)
    original_hash = user.password_hash

    response = client.post(
        "/settings/password",
        data={
            "current_password": "wrongwrong",
            "new_password": "brandnewpass",
            "confirm_password": "brandnewpass",
        },
        follow_redirects=True,
    )

    assert b"current password is not correct" in response.data
    db.session.refresh(user)
    assert user.password_hash == original_hash


def test_mismatched_confirmation_is_refused(client, make_user):
    user = make_user(email="pw3@t.com", password="longenough1")
    login_as(client, user)

    response = client.post(
        "/settings/password",
        data={
            "current_password": "longenough1",
            "new_password": "brandnewpass",
            "confirm_password": "differentpass",
        },
        follow_redirects=True,
    )

    assert b"do not match" in response.data
