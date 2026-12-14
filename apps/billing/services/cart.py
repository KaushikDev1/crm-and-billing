"""Validate browser drafts and retain only non-sensitive order inputs."""
from decimal import Decimal
import re

from django.conf import settings

from .catalog import Selection, quote_menu
from .pricing import Discount


def text(data, field, limit):
    value = data.get(field, "")
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"Invalid {field} (maximum {limit} characters).")
    try:
        return value.strip().encode().decode()
    except UnicodeError as exc:
        raise ValueError("Invalid text.") from exc


def discount(data):
    value = text(data, "discount", 22) or "0"
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value):
        raise ValueError("Enter a discount with up to two decimal places.")
    return Discount(Decimal(value), data.get("kind", "fixed"))


def calculate_cart(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid order.")
    mode = data.get("mode")
    if mode not in ("dine", "takeaway", "table"):
        raise ValueError("Choose an order type.")
    table = text(data, "table", 30) if mode == "table" else ""
    if mode == "table" and not table:
        raise ValueError("Enter a table number or name.")
    phone = text(data, "phone", 16)
    if phone and not re.fullmatch(r"\+?[0-9]{10,15}", phone):
        raise ValueError("Enter 10 to 15 phone digits.")
    rows = data.get("lines")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError("Include 1 to 100 items.")
    lines, selections = [], []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid order line.")
        extras = row.get("addons", [])
        if not isinstance(extras, list) or len(extras) > 100:
            raise ValueError("Invalid add-ons.")
        reduction = discount(row)
        choice = Selection(row.get("id"), row.get("qty"), reduction, row.get("variant"), tuple(extras))
        selections.append(choice)
        lines.append(dict(id=choice.item_id, qty=choice.quantity, variant=choice.variant_id,
                          addons=extras, note=text(row, "note", 200),
                          discount=str(reduction.value), kind=reduction.kind))

    bill = discount(data)
    interstate = data.get("interstate", False)
    quote = quote_menu(selections, interstate=interstate, bill_discount=bill)
    cart = dict(mode=mode, table=table, phone=phone, name=text(data, "name", 100),
                lines=lines, interstate=interstate, discount=str(bill.value), kind=bill.kind)
    return cart, quote


def approval_needed(quote):
    # Check the combined reduction per line to prevent stacking or dilution.
    return any((line.item_discount + line.bill_discount) * 100 >
               line.subtotal * settings.POS_DISCOUNT_LIMIT for line in quote.lines)
