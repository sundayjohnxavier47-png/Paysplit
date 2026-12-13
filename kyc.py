"""KYC and collection-account pages.

The BVN/NIN and selfie are sent to Dojah/HePaid and then discarded. We store
only the identity type, the last four digits and the decision.
"""

import base64

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from auth import current_user, login_required
from models import CollectionAccount, KycRecord, db
from services import audit
from services.notifications import notify
from services.ports import ProviderError, ProviderUnavailable

bp = Blueprint("kyc", __name__)

ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png"}
MAX_SELFIE_BYTES = 5 * 1024 * 1024


def _read_selfie(upload):
    if upload is None or not upload.filename:
        return None, "Choose a selfie image."
    extension = upload.filename.rsplit(".", 1)[-1].lower()
    if extension not in ALLOWED_IMAGE_EXTENSIONS:
        return None, "The selfie must be a JPG or PNG image."
    data = upload.read(MAX_SELFIE_BYTES + 1)
    if not data:
        return None, "The selfie file is empty."
    if len(data) > MAX_SELFIE_BYTES:
        return None, "The selfie must be smaller than 5 MB."
    return base64.b64encode(data).decode("ascii"), None


def _save_kyc(user, id_type, id_number, status, reference=None, reason=None):
    record = user.kyc
    if record is None:
        record = KycRecord(user_id=user.id)
        db.session.add(record)

    record.id_type = id_type
    record.id_last4 = id_number[-4:]
    record.status = status
    record.liveness_status = (
        "approved" if status == "approved"
        else "rejected" if status == "rejected"
        else "pending"
    )
    record.provider_reference = reference
    record.rejection_reason = reason
    db.session.commit()
    return record


@bp.route("/kyc", methods=["GET", "POST"])
@login_required
def index():
    user = current_user()

    if request.method == "POST":
        if user.kyc is not None and user.kyc.status == "approved":
            flash("Your identity is already approved.")
            return redirect(url_for("kyc.index"))

        id_type = request.form.get("id_type", "").strip().lower()
        id_number = request.form.get("id_number", "").strip()
        selfie, error = _read_selfie(request.files.get("selfie"))

        if id_type not in ("bvn", "nin"):
            flash("Choose BVN or NIN.")
        elif not (id_number.isdigit() and len(id_number) == 11):
            flash("The BVN or NIN must be exactly 11 digits.")
        elif error:
            flash(error)
        else:
            provider = current_app.extensions["verification_provider"]
            try:
                result = provider.start_kyc(
                    id_type=id_type, id_number=id_number, selfie_image=selfie
                )
            except ProviderError as exc:
                flash("Dojah could not verify your identity: {}".format(exc))
            except ProviderUnavailable:
                flash("Dojah is unavailable right now. Please try again in a moment.")
            else:
                status = result.status if result.status in (
                    "approved", "rejected", "in_review", "pending"
                ) else "pending"
                is_demo = (result.reference or "").startswith("demo_")
                record = _save_kyc(
                    user,
                    id_type,
                    id_number,
                    status,
                    reference=result.reference,
                    reason=result.message if status == "rejected" else None,
                )
                audit.log(user, "kyc_" + status, "kyc_record", record.id)
                if status == "approved":
                    if is_demo:
                        notify(
                            user,
                            "kyc_approved",
                            "DEMO identity check approved",
                            "This is a simulated verification for demo mode. "
                            "It is not a real provider result.",
                            link="/collection-account",
                            dedupe_key="kyc:{}:approved".format(record.id),
                        )
                        flash(
                            "DEMO verification approved. This is a simulated check, "
                            "not a real Dojah verification."
                        )
                    else:
                        notify(
                            user,
                            "kyc_approved",
                            "Identity approved",
                            "Your KYC is approved. Create your collection account next.",
                            link="/collection-account",
                            email=True,
                            dedupe_key="kyc:{}:approved".format(record.id),
                        )
                        flash("Identity approved. You can now create your collection account.")
                elif status == "rejected":
                    notify(
                        user,
                        "kyc_rejected",
                        "DEMO identity check rejected" if is_demo else "Identity verification rejected",
                        result.message or "Your identity verification was rejected.",
                        link="/kyc",
                        email=not is_demo,
                        dedupe_key="kyc:{}:rejected".format(record.id),
                    )
                    flash(result.message or "Identity verification was rejected.")
                else:
                    notify(
                        user,
                        "kyc_in_review",
                        "Identity verification in progress",
                        "Your KYC check is still in progress.",
                        link="/kyc",
                        dedupe_key="kyc:{}:{}".format(record.id, status),
                    )
                    flash("Verification is still in progress. Please check back shortly.")
                return redirect(url_for("kyc.index"))

    return render_template("kyc.html", user=user, kyc=user.kyc)


@bp.route("/collection-account", methods=["GET", "POST"])
@login_required
def collection_account():
    user = current_user()

    if user.kyc is None or user.kyc.status != "approved":
        flash("Identity verification must be approved before you can open a collection account.")
        return redirect(url_for("kyc.index"))

    account = user.collection_account

    if request.method == "POST":
        id_number = request.form.get("id_number", "").strip()
        if not (id_number.isdigit() and len(id_number) == 11):
            flash("Enter the same 11-digit BVN or NIN you used for verification.")
        else:
            provider = current_app.extensions["payment_provider"]
            try:
                result = provider.create_collection_account(
                    reference="paysplit_user_{}".format(user.id),
                    customer_email=user.email,
                    customer_name=user.full_name,
                    external_id=user.id,
                    identity_type=user.kyc.id_type,
                    identity_number=id_number,
                )
            except ProviderError as exc:
                flash("HePaid could not create the account: {}".format(exc))
            except ProviderUnavailable:
                flash("HePaid is unavailable right now. Please try again in a moment.")
            else:
                if account is None:
                    account = CollectionAccount(
                        user_id=user.id,
                        provider_reference=result.provider_reference,
                    )
                    db.session.add(account)

                account.provider_reference = result.provider_reference
                account.provider_account_id = result.provider_id
                account.status = result.status
                account.account_name = result.account_name
                account.failure_reason = result.failure_reason
                if result.accounts:
                    first = result.accounts[0]
                    account.bank_name = first.bank_name
                    account.bank_code = first.bank_code
                    account.account_number = first.account_number

                db.session.commit()
                is_demo = (result.provider_reference or "").startswith("demo_")
                audit.log(
                    user, "collection_account_" + result.status,
                    "collection_account", account.id,
                )
                if result.status == "active":
                    notify(
                        user,
                        "collection_account_ready",
                        "DEMO collection account ready" if is_demo else "Collection account ready",
                        "Your {} collection account is active. Salary can be paid into it.".format(
                            "simulated" if is_demo else "HePaid"
                        ),
                        link="/collection-account",
                        email=not is_demo,
                        dedupe_key="collection:{}:active".format(account.id),
                    )
                    if is_demo:
                        flash(
                            "DEMO collection account created. It is simulated; "
                            "no real bank account was opened."
                        )
                    else:
                        flash("Collection account created. Salary can now be paid into it.")
                elif result.status == "failed":
                    flash("HePaid could not create the account. You can try again.")
                else:
                    flash("Collection account requested. Dojah/HePaid is still setting it up.")
                return redirect(url_for("kyc.collection_account"))

    return render_template(
        "collection_account.html",
        user=user,
        kyc=user.kyc,
        account=account,
    )
