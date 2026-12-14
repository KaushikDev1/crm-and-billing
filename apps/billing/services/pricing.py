"""Deterministic INR quotes. No database access or invoice mutations."""
from dataclasses import dataclass
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext

from .tax import PAISA, RATES, ZERO, Tax, line_tax, money


def validate_amount(value, maximum, label):
    if (not isinstance(value, Decimal) or not value.is_finite()
            or value < ZERO):
        raise ValueError(f"Invalid {label}. Use a non-negative decimal.")
    if value > maximum:
        raise ValueError(f"The {label} cannot exceed {maximum}.")
    if value != money(value):
        raise ValueError(f"The {label} may have at most two decimal places.")


@dataclass(frozen=True)
class Discount:
    value: Decimal = ZERO
    kind: str = "fixed"

    def apply(self, amount):
        if self.kind not in ("fixed", "percent"):
            raise ValueError("Choose fixed or percent discount.")
        percent = self.kind == "percent"
        limit = 100 if percent else amount
        validate_amount(self.value, limit, "discount")
        if percent:
            return money(amount * money(self.value) / 100)
        return money(self.value)


@dataclass(frozen=True)
class Line:
    unit_price: Decimal
    gst_rate: int
    quantity: int = 1
    discount: Discount = Discount()


@dataclass(frozen=True)
class PricedLine:
    source: Line
    subtotal: Decimal
    item_discount: Decimal
    bill_discount: Decimal
    rate: int
    tax: Tax


@dataclass(frozen=True)
class Quote:
    lines: tuple[PricedLine, ...]
    subtotal: Decimal
    item_discount: Decimal
    bill_discount: Decimal
    tax: Tax
    round_off: Decimal
    grand_total: Decimal

    @property
    def discount(self):
        return self.item_discount + self.bill_discount


def _allocate(discount, balances):
    """Largest remainders in integer paise, with input order breaking ties."""
    if not discount:
        return [ZERO] * len(balances)
    weights = [int(balance * 100) for balance in balances]
    total = sum(weights)
    cents = int(discount * 100)
    shares = [divmod(cents * weight, total) for weight in weights]
    result = [whole * PAISA for whole, _ in shares]
    leftover = cents - sum(whole for whole, _ in shares)
    order = sorted(range(len(shares)), key=lambda i: shares[i][1], reverse=True)
    for i in order[:leftover]:
        result[i] += PAISA
    return result


def calculate(lines, *, inclusive, interstate, gst_enabled=True, service_percent=ZERO,
              bill_discount=Discount(), round_rupees=True):
    """Apply line discounts, prorate bill discount, compute GST and round once."""
    with localcontext(Context(prec=40, rounding=ROUND_HALF_UP)):
        if any(type(flag) is not bool for flag in (inclusive, interstate, gst_enabled, round_rupees)):
            raise ValueError("Pricing flags must be boolean.")
        validate_amount(service_percent, 100, "service percentage")
        if not isinstance(bill_discount, Discount):
            raise ValueError("Expected a bill discount.")
        entries = []
        balances = []
        for line in lines:
            if not isinstance(line, Line) or not isinstance(line.discount, Discount):
                raise ValueError("Invalid pricing line.")
            validate_amount(line.unit_price, Decimal("9999999999.99"), "unit price")
            if type(line.quantity) is not int or not 1 <= line.quantity <= 999999:
                raise ValueError("Quantity must be an integer from 1 to 999999.")
            if type(line.gst_rate) is not int or line.gst_rate not in RATES:
                raise ValueError("Unsupported GST rate.")
            subtotal = money(line.unit_price * line.quantity)
            discount = line.discount.apply(subtotal)
            entries.append((line, subtotal, discount))
            balances.append(subtotal - discount)
        if not entries:
            raise ValueError("At least one item is required.")
        discount = bill_discount.apply(sum(balances, ZERO))
        allocations = _allocate(discount, balances)
        priced = []
        for (line, subtotal, reduction), balance, share in zip(entries, balances, allocations):
            rate = line.gst_rate if gst_enabled else 0
            tax = line_tax(balance - share, rate, inclusive=inclusive,
                           interstate=interstate, service_percent=service_percent)
            priced.append(PricedLine(line, subtotal, reduction, share, rate, tax))

        def total(field):
            return sum((getattr(row.tax, field) for row in priced), ZERO)

        tax = Tax(total("taxable"), total("service_charge"), total("cgst"),
                  total("sgst"), total("igst"))
        due = money(tax.total.quantize(Decimal(1))) if round_rupees else tax.total
        return Quote(tuple(priced), sum(row.subtotal for row in priced),
                     sum(row.item_discount for row in priced), discount, tax,
                     due - tax.total, due)
