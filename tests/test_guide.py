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


def test_rule_form_explains_how_to_add_a_beneficiary(
    client, make_user, make_wallet, make_beneficiary
):
    user = make_user()
    make_wallet(user)
    make_beneficiary(user)
    login_as(client, user)

    response = client.get("/rules/new")

    # The select lists the saved beneficiary with its account details.
    assert b"Mother" in response.data
    assert b"0123456789" in response.data
    assert b"ADA OBI" in response.data

    # With no beneficiary saved, the page explains the next step.
    other = make_user(email="nob@t.com")
    make_wallet(other, name="Rent 2")
    login_as(client, other)
    response = client.get("/rules/new")
    assert b"No bank beneficiaries yet" in response.data
    assert b"Add a beneficiary" in response.data
