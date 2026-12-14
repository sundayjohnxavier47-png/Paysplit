"""The in-app guide and the "set your salary plan first" prompt."""

from tests.test_web import login_as


def test_guide_requires_login(client):
    response = client.get("/guide")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_guide_is_available_to_users(client, make_user):
    user = make_user()
    login_as(client, user)

    response = client.get("/guide")

    assert response.status_code == 200
    assert b"How to use PaySplit" in response.data


def test_rule_form_asks_for_income_before_showing_the_form(
    client, make_user, make_wallet
):
    user = make_user(income=0)
    make_wallet(user)
    login_as(client, user)

    response = client.get("/rules/new")

    assert b"Set your salary plan first" in response.data
    assert b"Activate Split Rule" not in response.data


def test_dashboard_prompts_for_income_when_it_is_missing(client, make_user):
    user = make_user(income=0)
    login_as(client, user)

    response = client.get("/dashboard")

    assert b"Set your salary plan first" in response.data
    assert b"Set expected income" in response.data
