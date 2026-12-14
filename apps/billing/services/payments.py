"""Tender validation and the offline contract for a future Razorpay adapter."""
import re
from decimal import Decimal
from typing import Protocol

from .tax import ZERO


class Gateway(Protocol):
    def verify(self, *, mode: str, reference: str, amount: Decimal) -> bool:
        """Return whether the provider confirms this INR payment."""
        ...


class MockRazorpay:
    def verify(self, *, mode, reference, amount):
        return amount > 0 and mode in ("card", "upi") and not reference.startswith("FAIL-")


def allocate(total, entries, gateway: Gateway):
    if not isinstance(entries, list) or not 1 <= len(entries) <= 3:
        raise ValueError("Select one to three payment modes.")
    parts = {}
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError("Invalid payment.")
        mode = row.get("mode")
        value = row.get("amount")
        if mode not in ("cash", "upi", "card") or mode in parts:
            raise ValueError("Use each payment mode once.")
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]{1,2})?", value):
            raise ValueError("Use an INR amount with at most two decimal places.")
        amount = Decimal(value)
        if not amount and (total or mode != "cash" or len(entries) != 1):
            raise ValueError("Payment amounts must be positive.")
        ref = row.get("reference", "")
        if mode != "cash":
            if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,64}", ref):
                raise ValueError("Enter a valid UPI or card transaction reference.")
            ref = ref.upper()
        parts[mode] = dict(mode=mode, amount=amount, tendered=amount,
                           reference=ref if mode != "cash" else "")

    paid = sum((part["amount"] for part in parts.values()), ZERO)
    change = paid - total
    if change < 0:
        raise ValueError("Payment is short.")
    if change > 0:
        if "cash" not in parts or change >= parts["cash"]["amount"]:
            raise ValueError("Only the cash portion can include change.")
        parts["cash"]["amount"] -= change
    for part in parts.values():
        if part["mode"] != "cash" and not gateway.verify(
            mode=part["mode"], reference=part["reference"], amount=part["amount"]
        ):
            raise ValueError("Mock payment declined.")
    return list(parts.values())
