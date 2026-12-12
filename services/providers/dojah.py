"""Dojah KYC adapter.

The sandbox is synchronous: one call checks liveness, another matches the
selfie against the photo on the BVN/NIN record. We store only the decision and
the last four digits; the number and image are never written to our database.
"""

import uuid

import requests

from services.ports import (
    KycStartResult,
    ProviderError,
    ProviderUnavailable,
    VerificationProvider,
    WebhookVerificationError,
)


class DojahVerificationProvider(VerificationProvider):
    def __init__(self, app_id, secret_key, base_url, timeout=25, session=None):
        self.app_id = app_id
        self.secret_key = secret_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()

    def _request(self, method, path, *, params=None, body=None):
        if not self.app_id or not self.secret_key:
            raise ProviderError("DOJAH_APP_ID and DOJAH_PRIVATE_KEY are not set on the server.")

        headers = {
            # Dojah expects the raw secret key, not "Bearer <key>".
            "Authorization": self.secret_key,
            "AppId": self.app_id,
            "Accept": "application/json",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"

        try:
            response = self.session.request(
                method, self.base_url + path, params=params, json=body,
                headers=headers, timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ProviderUnavailable(
                "No response from Dojah ({}).".format(exc.__class__.__name__)
            )

        if response.status_code in (429, 424) or response.status_code >= 500:
            raise ProviderUnavailable(
                "Dojah is unavailable (HTTP {}).".format(response.status_code)
            )

        try:
            payload = response.json()
        except ValueError:
            raise ProviderUnavailable(
                "Unreadable reply from Dojah (HTTP {}).".format(response.status_code)
            )

        if not response.ok:
            message = payload.get("error") or payload.get("message") or "Dojah rejected the request."
            raise ProviderError(
                str(message), code=str(response.status_code), status_code=response.status_code
            )

        return payload.get("entity") or payload

    def start_kyc(self, *, id_type, id_number, selfie_image=None, callback_url=None):
        id_type = (id_type or "").lower()
        if id_type not in ("bvn", "nin"):
            raise ProviderError("Identity type must be BVN or NIN.")
        if not id_number or len(id_number) != 11 or not id_number.isdigit():
            raise ProviderError("Identity number must be 11 digits.")
        if not selfie_image:
            raise ProviderError("A selfie image is required.")

        # First: is this a live person, not a photo of a photo?
        liveness = self._request(
            "POST", "/api/v1/ml/liveness", body={"image": selfie_image}
        )
        live = bool((liveness.get("liveness") or {}).get("liveness_check"))
        if not live:
            return KycStartResult(
                reference="dojah_" + uuid.uuid4().hex,
                status="rejected",
                message="Liveness check failed. Please take a fresh selfie.",
            )

        # Second: does the selfie match the identity record?
        identity = self._request(
            "POST",
            "/api/v1/kyc/{}/verify".format(id_type),
            body={
                id_type: id_number,
                "selfie_image": selfie_image,
                "threshold": 90,
            },
        )
        match = (identity.get("selfie_verification") or {})
        confidence = match.get("confidence_value")

        if match.get("match") is True:
            message = "Identity and selfie match."
            if confidence is not None:
                message += " Confidence {:.1f}%.".format(float(confidence))
            return KycStartResult(
                reference="dojah_" + uuid.uuid4().hex,
                status="approved",
                message=message,
            )

        return KycStartResult(
            reference="dojah_" + uuid.uuid4().hex,
            status="rejected",
            message="The selfie did not match the identity record.",
        )

    def get_status(self, reference):
        # The synchronous sandbox flow has no status lookup by reference; our
        # own KycRecord is the source of truth after `start_kyc` returns.
        raise ProviderError(
            "Dojah status cannot be re-queried without the BVN/NIN; use the stored KYC record."
        )

    def handle_webhook(self, headers, raw_body):
        # This build uses the synchronous verification calls above, not a Dojah
        # hosted flow, so there is no Dojah webhook to accept.
        raise WebhookVerificationError("Dojah webhooks are not used in this flow.")
