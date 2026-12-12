"""Manual check against the REAL HePaid and Dojah sandboxes.

Usage:
    python scripts/sandbox_check.py
    python scripts/sandbox_check.py --selfie path/to/selfie.jpg
    python scripts/sandbox_check.py --create-account
    python scripts/sandbox_check.py --resolve-bank-code 058 --resolve-account 0123456789

It never prints a secret, a full BVN/NIN or an image. It does not send money
unless you explicitly ask it to create a test virtual account.
"""

import argparse
import base64
import os
import sys
import uuid

import requests
from dotenv import load_dotenv

load_dotenv()

HEPAID_KEY = os.environ.get("HEPAID_SECRET_KEY", "")
HEPAID_URL = os.environ.get(
    "HEPAID_BASE_URL", "https://hepaid-be-dev-14573850302.europe-west1.run.app/v1"
).rstrip("/")
DOJAH_APP = os.environ.get("DOJAH_APP_ID", "")
DOJAH_KEY = os.environ.get("DOJAH_PRIVATE_KEY", "")
DOJAH_URL = os.environ.get("DOJAH_BASE_URL", "https://sandbox.dojah.io").rstrip("/")

TEST_BVN = "22222222222"
TEST_NIN = "70123456789"
TIMEOUT = 25
failures = 0


def report(ok, label, detail=""):
    global failures
    if ok:
        print("  OK       {} {}".format(label, detail).rstrip())
    else:
        failures += 1
        print("  FAILED   {} {}".format(label, detail).rstrip())


def masked(value):
    value = str(value or "")
    return "•" * max(0, len(value) - 4) + value[-4:] if value else "—"


def hepaid_request(method, path, *, params=None, body=None, idempotency_key=None):
    headers = {"Authorization": "Bearer " + HEPAID_KEY, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
        headers["Idempotency-Key"] = idempotency_key or uuid.uuid4().hex
    response = requests.request(
        method, HEPAID_URL + path, params=params, json=body,
        headers=headers, timeout=TIMEOUT,
    )
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    return response, payload


def check_hepaid(args):
    print("\nHePaid sandbox")
    if not HEPAID_KEY:
        report(False, "HEPAID_SECRET_KEY", "is not set in .env")
        return
    if not HEPAID_KEY.startswith("hp_test_"):
        report(False, "key mode", "does not look like a test key")

    response, payload = hepaid_request("GET", "/banks", params={"currency": "NGN"})
    if response.ok and payload.get("success"):
        banks = payload.get("data") or []
        report(True, "bank list", "({} banks)".format(len(banks)))
    else:
        report(False, "bank list", "HTTP {}: {}".format(
            response.status_code, (payload.get("error") or {}).get("message", "")
        ))
        return

    response, payload = hepaid_request("GET", "/balances")
    if response.ok and payload.get("success"):
        balances = payload.get("data") or []
        for item in balances:
            report(
                True, "balance {}".format(item.get("currency", "")),
                "available={} inTransit={}".format(
                    item.get("available"), item.get("inTransit")
                ),
            )
    else:
        report(False, "balances", "HTTP {}".format(response.status_code))

    if args.resolve_bank_code and args.resolve_account:
        response, payload = hepaid_request(
            "GET", "/banks/resolve",
            params={
                "currency": "NGN",
                "bankCode": args.resolve_bank_code,
                "accountNumber": args.resolve_account,
            },
        )
        if response.ok and payload.get("success"):
            data = payload.get("data") or {}
            report(
                True, "name enquiry",
                "{} · {} · {}".format(
                    data.get("bankName"), masked(data.get("accountNumber")),
                    data.get("accountName"),
                ),
            )
        else:
            report(False, "name enquiry", "HTTP {}: {}".format(
                response.status_code, (payload.get("error") or {}).get("message", "")
            ))

    if args.create_account:
        reference = "sandboxcheck_" + uuid.uuid4().hex[:10]
        response, payload = hepaid_request(
            "POST", "/virtual-accounts",
            body={
                "reference": reference,
                "customer": {
                    "email": "sandbox-check@example.com",
                    "name": "Sandbox Check",
                    "externalId": "sandbox_check",
                },
                "accountName": "Sandbox Check",
                "currency": "NGN",
                "identity": {"type": "Bvn", "number": TEST_BVN},
            },
            idempotency_key="va_" + reference,
        )
        if response.ok and payload.get("success"):
            data = payload.get("data") or {}
            accounts = data.get("accounts") or []
            first = accounts[0] if accounts else {}
            report(
                True, "virtual account",
                "{} · {} · {}".format(
                    first.get("bankName"), masked(first.get("accountNumber")),
                    data.get("status"),
                ),
            )
        else:
            report(False, "virtual account", "HTTP {}: {}".format(
                response.status_code, (payload.get("error") or {}).get("message", "")
            ))


def dojah_headers():
    return {
        # Dojah wants the raw secret key, with no "Bearer" prefix.
        "Authorization": DOJAH_KEY,
        "AppId": DOJAH_APP,
        "Accept": "application/json",
    }


def check_dojah(args):
    print("\nDojah sandbox")
    if not DOJAH_APP or not DOJAH_KEY:
        report(False, "credentials", "DOJAH_APP_ID or DOJAH_PRIVATE_KEY is not set")
        return

    response = requests.get(
        DOJAH_URL + "/api/v1/kyc/bvn/full",
        params={"bvn": TEST_BVN}, headers=dojah_headers(), timeout=TIMEOUT,
    )
    if response.ok:
        entity = (response.json() or {}).get("entity") or {}
        report(
            True, "BVN lookup",
            "{} · {}".format(
                masked(entity.get("bvn") or TEST_BVN),
                " ".join(
                    filter(None, [entity.get("first_name"), entity.get("last_name")])
                ),
            ),
        )
    else:
        report(False, "BVN lookup", "HTTP {}".format(response.status_code))

    response = requests.get(
        DOJAH_URL + "/api/v1/kyc/nin",
        params={"nin": TEST_NIN}, headers=dojah_headers(), timeout=TIMEOUT,
    )
    if response.ok:
        entity = (response.json() or {}).get("entity") or {}
        report(
            True, "NIN lookup",
            "{} · {}".format(
                masked(entity.get("nin") or TEST_NIN),
                " ".join(
                    filter(None, [entity.get("first_name"), entity.get("last_name")])
                ),
            ),
        )
    else:
        report(False, "NIN lookup", "HTTP {}".format(response.status_code))

    if not args.selfie:
        print("  (add --selfie path/to/selfie.jpg to test liveness + face match)")
        return

    with open(args.selfie, "rb") as handle:
        image = base64.b64encode(handle.read()).decode("ascii")

    response = requests.post(
        DOJAH_URL + "/api/v1/ml/liveness",
        json={"image": image}, headers=dojah_headers(), timeout=TIMEOUT,
    )
    if response.ok:
        entity = (response.json() or {}).get("entity") or {}
        live = bool((entity.get("liveness") or {}).get("liveness_check"))
        report(live, "liveness", "passed" if live else "did not pass")
    else:
        report(False, "liveness", "HTTP {}".format(response.status_code))

    id_number = args.id_number or (TEST_NIN if args.id_type == "nin" else TEST_BVN)
    response = requests.post(
        DOJAH_URL + "/api/v1/kyc/{}/verify".format(args.id_type),
        json={
            args.id_type: id_number,
            "selfie_image": image,
            "threshold": 90,
        },
        headers=dojah_headers(), timeout=TIMEOUT,
    )
    if response.ok:
        entity = (response.json() or {}).get("entity") or {}
        match = entity.get("selfie_verification") or {}
        report(
            bool(match.get("match")),
            "{} selfie match".format(args.id_type.upper()),
            "confidence={}".format(match.get("confidence_value")),
        )
    else:
        report(False, "selfie match", "HTTP {}".format(response.status_code))


def main():
    parser = argparse.ArgumentParser(description="Check the real PaySplit sandboxes.")
    parser.add_argument("--skip-hepaid", action="store_true")
    parser.add_argument("--skip-dojah", action="store_true")
    parser.add_argument("--create-account", action="store_true",
                        help="create one test HePaid virtual account")
    parser.add_argument("--resolve-bank-code")
    parser.add_argument("--resolve-account")
    parser.add_argument("--selfie", help="path to a JPG/PNG selfie")
    parser.add_argument("--id-type", choices=["bvn", "nin"], default="bvn")
    parser.add_argument("--id-number")
    args = parser.parse_args()

    if not args.skip_hepaid:
        check_hepaid(args)
    if not args.skip_dojah:
        check_dojah(args)

    print("\n{} check(s) failed.".format(failures) if failures else "\nAll checks passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
