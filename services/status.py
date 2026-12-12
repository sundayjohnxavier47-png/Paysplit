"""Normalise provider status words into PaySplit's own small set.

Keeping this separate means the webhook handler does not have to import a
provider adapter just to understand a status string.
"""


def normalise_transfer_status(value):
    raw = (value or "").lower()
    if raw in ("succeeded", "success"):
        return "success"
    if raw in ("failed", "reversed"):
        return "failed"
    if raw == "retrying":
        return "retrying"
    # Pending and Processing mean "not decided yet".
    return "pending"


def normalise_account_status(value):
    raw = (value or "").lower()
    if raw == "active":
        return "active"
    if raw in ("failed", "deallocated"):
        return "failed"
    return "pending"


def normalise_transaction_status(value):
    raw = (value or "").lower()
    if raw in ("succeeded", "success"):
        return "success"
    if raw in ("failed", "abandoned", "reversed"):
        return "failed"
    return "pending"
