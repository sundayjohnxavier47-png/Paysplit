import io

from models import CollectionAccount, KycRecord
from services.ports import KycStartResult, ProviderError


def login(client, user, password="longenough1"):
    return client.post("/login", data={"email": user.email, "password": password})


def upload_kyc(
    client, id_type="bvn", id_number="22222222222",
    filename="selfie.jpg", content=b"fake-image-bytes",
):
    return client.post(
        "/kyc",
        data={
            "id_type": id_type,
            "id_number": id_number,
            "selfie": (io.BytesIO(content), filename),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )


def test_kyc_requires_login(client):
    response = client.get("/kyc")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_approved_kyc_stores_only_type_last4_and_decision(
    client, make_user, fake_verification
):
    user = make_user()
    login(client, user)

    response = upload_kyc(client, id_type="bvn", id_number="22222222222")

    assert response.status_code == 200
    record = KycRecord.query.filter_by(user_id=user.id).one()
    assert record.status == "approved"
    assert record.id_type == "bvn"
    assert record.id_last4 == "2222"
    assert record.provider_reference == "dojah_ref"
    assert fake_verification.start_calls[0]["id_number"] == "22222222222"
    assert fake_verification.start_calls[0]["id_type"] == "bvn"


def test_rejected_kyc_blocks_the_collection_account(
    client, make_user, fake_verification
):
    fake_verification.result = KycStartResult(
        reference="dojah_bad", status="rejected", message="Selfie did not match."
    )
    user = make_user()
    login(client, user)

    upload_kyc(client)
    record = KycRecord.query.filter_by(user_id=user.id).one()

    assert record.status == "rejected"
    assert "did not match" in record.rejection_reason
    assert CollectionAccount.query.count() == 0

    response = client.get("/collection-account", follow_redirects=True)
    assert b"must be approved" in response.data


def test_collection_account_requires_approved_kyc(client, make_user):
    user = make_user()
    login(client, user)

    response = client.get("/collection-account")
    assert response.status_code == 302
    assert "/kyc" in response.headers["Location"]

    client.post("/collection-account", data={"id_number": "22222222222"})
    assert CollectionAccount.query.count() == 0


def test_collection_account_is_created_without_storing_the_number(
    client, make_user, approve_kyc, fake_provider
):
    user = make_user()
    approve_kyc(user)
    login(client, user)

    response = client.post(
        "/collection-account",
        data={"id_number": "22222222222"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    account = CollectionAccount.query.filter_by(user_id=user.id).one()
    assert account.status == "active"
    assert account.provider_reference == "paysplit_user_{}".format(user.id)
    assert account.account_name == "Ada Obi"
    # There is no id_number column; only the KYC last four digits exist.
    assert not hasattr(account, "id_number")


def test_unverified_user_cannot_reach_kyc(client, fake_mailer):
    client.post(
        "/register",
        data={
            "email": "new@example.com",
            "password": "longenough1",
            "full_name": "New Person",
        },
    )

    response = client.get("/kyc")

    assert response.status_code == 302
    assert "/verify-email" in response.headers["Location"]


def test_missing_selfie_is_rejected(client, make_user, fake_verification):
    user = make_user()
    login(client, user)

    response = client.post(
        "/kyc",
        data={"id_type": "bvn", "id_number": "22222222222"},
        follow_redirects=True,
    )

    assert b"Choose a selfie" in response.data
    assert KycRecord.query.count() == 0
    assert fake_verification.start_calls == []


def test_dojah_error_is_shown_without_saving_a_record(
    client, make_user, fake_verification
):
    fake_verification.error = ProviderError("Dojah says no.")
    user = make_user()
    login(client, user)

    response = upload_kyc(client)

    assert b"could not verify" in response.data
    assert KycRecord.query.count() == 0
