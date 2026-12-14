"""GST on a discounted line, including any taxable service charge."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

PAISA = Decimal("0.01")
ZERO = Decimal("0.00")
RATES = (0, 5, 12, 18)


def money(value):
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Tax:
    taxable: Decimal
    service_charge: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal

    @property
    def total_tax(self):
        return self.cgst + self.sgst + self.igst

    @property
    def total(self):
        return self.taxable + self.total_tax


def line_tax(amount, rate, *, inclusive, interstate, service_percent):
    """Internal helper for validated Decimal amounts and integer GST rates."""
    included = money(amount * rate / (100 + rate)) if inclusive else ZERO
    base = amount - included
    charge = money(base * service_percent / 100)
    taxable = base + charge
    # Preserve the exact displayed price when extracting GST from inclusive lines.
    gst = included + money(charge * rate / 100) if inclusive else money(taxable * rate / 100)
    if interstate:
        return Tax(taxable, charge, ZERO, ZERO, gst)
    central = money(gst / 2)
    return Tax(taxable, charge, central, gst - central, ZERO)
