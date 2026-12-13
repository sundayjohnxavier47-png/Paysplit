"""Clearly labelled simulation providers.

These are NOT mocks of the real APIs and never claim a provider answered.
They exist so the complete user journey can be demonstrated when a sandbox
integration is unavailable. Everything they produce is prefixed with `demo_`
or labelled `DEMO`, and the UI says DEMO MODE.

Real code paths (HePaid, Dojah) remain untouched and are used whenever their
credentials are configured.
"""

import uuid

from services.ports import (
    Bank,
    CollectionAccountResult,
    KycStartResult,
    KycStatusResult,
    PaymentProvider,
    ProviderBankAccount,
    ResolvedAccount,
    TransactionResult,
    TransferResult,
    VerificationProvider,
    WebhookVerificationError,
)

DEMO_BANKS = [
    Bank(code="000", name="PaySplit Demo Bank"),
    Bank(code="058", name="GTBank"),
    Bank(code="044", name="Access Bank"),
]


class DemoPaymentProvider(PaymentProvider):
    """Simulated payments. No network call is ever made."""

    mode = "Demo"
    is_demo = True

    def __init__(self):
        # Set by the dashboard when the user ticks "simulate a failed transfer".
        self.fail_next = False

    def fail_next_transfer(self):
        self.fail_next = True

    def create_collection_account(
        self, *, reference, customer_email, customer_name, external_id,
        identity_type, identity_number,
    ):
        number = "9000{:06d}".format(int(external_id) % 1_000_000)
        return CollectionAccountResult(
            provider_reference="demo_" + reference,
            provider_id="demo_va_" + uuid.uuid4().hex[:8],
            status="active",
            account_name=customer_name or "DEMO ACCOUNT",
            accounts=(
                ProviderBankAccount(
                    bank_code="000",
                    bank_name="PaySplit Demo Bank",
                    account_number=number,
                    account_name=customer_name or "DEMO ACCOUNT",
                ),
            ),
        )

    def transfer(
        self, *, reference, amount, bank_code, bank_name, account_number,
        account_name, narration, idempotency_key,
    ):
        if self.fail_next:
            self.fail_next = False
            return TransferResult(
                provider_reference="demo_" + reference,
                provider_id="demo_trf_" + uuid.uuid4().hex[:8],
                status="failed",
                failure_reason="DEMO: simulated provider refusal.",
                amount=amount,
            )
        return TransferResult(
            provider_reference="demo_" + reference,
            provider_id="demo_trf_" + uuid.uuid4().hex[:8],
            status="success",
            amount=amount,
        )

    def resolve_account(self, *, bank_code, account_number):
        bank_name = "PaySplit Demo Bank"
        for bank in DEMO_BANKS:
            if bank.code == bank_code:
                bank_name = bank.name
        return ResolvedAccount(
            bank_code=bank_code,
            bank_name=bank_name,
            account_number=account_number,
            account_name="DEMO ACCOUNT " + account_number[-4:],
        )

    def list_banks(self):
        return list(DEMO_BANKS)

    def handle_webhook(self, headers, raw_body):
        raise WebhookVerificationError("Demo mode does not accept webhooks.")

    def get_transfer(self, reference):
        return TransferResult(
            provider_reference=reference,
            provider_id="demo_lookup",
            status="success",
            amount=0,
        )

    def get_transaction(self, reference):
        return TransactionResult(
            provider_reference=reference,
            provider_id="demo_lookup",
            status="success",
            amount=0,
            amount_paid=0,
            currency="NGN",
        )

    def get_collection_account(self, reference):
        return CollectionAccountResult(
            provider_reference=reference,
            provider_id="demo_lookup",
            status="active",
            account_name="DEMO ACCOUNT",
        )


class DemoVerificationProvider(VerificationProvider):
    """Simulated KYC. It never contacts a provider and never claims to."""

    is_demo = True

    def start_kyc(self, *, id_type, id_number, selfie_image=None, callback_url=None):
        # Keep the same basic validation, so the demo still behaves like the app.
        if not id_number or len(id_number) != 11 or not id_number.isdigit():
            return KycStartResult(
                reference="demo_kyc_" + uuid.uuid4().hex[:8],
                status="rejected",
                message="DEMO: the BVN or NIN must be 11 digits.",
            )
        if not selfie_image:
            return KycStartResult(
                reference="demo_kyc_" + uuid.uuid4().hex[:8],
                status="rejected",
                message="DEMO: a selfie is required.",
            )
        return KycStartResult(
            reference="demo_kyc_" + uuid.uuid4().hex[:8],
            status="approved",
            message="DEMO verification: simulated identity check, not a provider result.",
        )

    def get_status(self, reference):
        return KycStatusResult(reference=reference, status="approved")

    def handle_webhook(self, headers, raw_body):
        raise WebhookVerificationError("Demo mode does not accept webhooks.")
