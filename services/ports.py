"""The two seams between PaySplit's business logic and real providers.

The split engine, ledger and scheduler only import this file. They never import
HePaid or Dojah, so a provider can be swapped without touching the money logic.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional


class ProviderError(Exception):
    """The provider clearly said no. The money did NOT move."""

    def __init__(self, message, code=None, status_code=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class ProviderUnavailable(Exception):
    """No clear answer (network, timeout, 5xx, rate limit).

    The outcome is unknown, so the caller must not assume success or failure.
    """


class WebhookVerificationError(Exception):
    """The webhook signature was missing, wrong, or too old."""


@dataclass(frozen=True)
class Bank:
    code: str
    name: str
    logo_url: Optional[str] = None


@dataclass(frozen=True)
class ResolvedAccount:
    bank_code: str
    bank_name: str
    account_number: str
    account_name: str


@dataclass(frozen=True)
class ProviderBankAccount:
    bank_code: str
    bank_name: str
    account_number: str
    account_name: str


@dataclass(frozen=True)
class CollectionAccountResult:
    provider_reference: str
    provider_id: str
    status: str  # pending / active / failed
    account_name: str
    accounts: tuple = field(default_factory=tuple)  # tuple[ProviderBankAccount, ...]
    failure_reason: Optional[str] = None


@dataclass(frozen=True)
class TransferResult:
    provider_reference: str
    provider_id: str
    status: str  # pending / success / failed / retrying
    failure_reason: Optional[str] = None
    fee: int = 0  # kobo charged by the provider
    amount: int = 0  # kobo sent, when the provider reports it


@dataclass(frozen=True)
class TransactionResult:
    """A payment seen from the provider's side, used to verify a webhook."""

    provider_reference: str
    provider_id: str
    status: str  # pending / success / failed
    amount: int
    amount_paid: int
    currency: str
    source: Optional[str] = None
    virtual_account_id: Optional[str] = None
    sender_name: Optional[str] = None
    paid_at: Optional[str] = None


@dataclass(frozen=True)
class ProviderEvent:
    event_id: str
    event_type: str
    data: Mapping[str, Any]
    mode: Optional[str] = None


@dataclass(frozen=True)
class KycStartResult:
    reference: str
    status: str  # pending / in_review / approved / rejected
    message: Optional[str] = None


@dataclass(frozen=True)
class KycStatusResult:
    reference: str
    status: str  # pending / in_review / approved / rejected
    reason: Optional[str] = None
    id_type: Optional[str] = None
    id_last4: Optional[str] = None


class PaymentProvider(ABC):
    @abstractmethod
    def create_collection_account(
        self, *, reference, customer_email, customer_name, external_id,
        identity_type, identity_number,
    ) -> CollectionAccountResult:
        """Open a dedicated virtual account for one user."""

    @abstractmethod
    def transfer(
        self, *, reference, amount, bank_code, bank_name, account_number,
        account_name, narration, idempotency_key,
    ) -> TransferResult:
        """Send money to a bank account. `reference` is ours and must be unique."""

    @abstractmethod
    def resolve_account(self, *, bank_code, account_number) -> ResolvedAccount:
        """Name enquiry: check the account exists and learn the real account name."""

    @abstractmethod
    def list_banks(self) -> list:
        """Return `Bank` objects for the country/currency in use."""

    @abstractmethod
    def handle_webhook(self, headers, raw_body: bytes) -> ProviderEvent:
        """Verify the signature and turn the raw request into a normalised event."""

    @abstractmethod
    def get_transfer(self, reference: str) -> TransferResult:
        """Read the provider's current state. Used for reconciliation."""

    @abstractmethod
    def get_transaction(self, reference: str) -> TransactionResult:
        """Read a pay-in, so a webhook can be checked against the provider."""

    @abstractmethod
    def get_collection_account(self, reference: str) -> CollectionAccountResult:
        """Read the provider's current state for a virtual account."""


class VerificationProvider(ABC):
    @abstractmethod
    def start_kyc(
        self, *, id_type, id_number, selfie_image=None, callback_url=None
    ) -> KycStartResult:
        """Run a BVN/NIN check plus a liveness/selfie check."""

    @abstractmethod
    def get_status(self, reference: str) -> KycStatusResult:
        """Ask the provider for the current KYC decision."""

    @abstractmethod
    def handle_webhook(self, headers: Mapping, raw_body: bytes) -> ProviderEvent:
        """Verify and normalise a KYC webhook."""
