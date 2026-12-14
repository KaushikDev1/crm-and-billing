from decimal import Decimal as D, localcontext

import pytest

from apps.billing.services.pricing import Discount, Line, calculate


def quote(*lines, inclusive=False, interstate=False, **kwargs):
    return calculate(lines, inclusive=inclusive, interstate=interstate, **kwargs)


@pytest.mark.parametrize("rate", [0, 5, 12, 18])
@pytest.mark.parametrize("inclusive", [True, False])
@pytest.mark.parametrize("interstate", [True, False])
def test_slabs(rate, inclusive, interstate):
    price = D(100 + rate if inclusive else 100)
    bill = quote(Line(price, rate), inclusive=inclusive, interstate=interstate)
    assert bill.tax.taxable == 100
    assert bill.tax.total_tax == rate
    assert bill.grand_total == 100 + rate
    assert bill.tax.igst == (rate if interstate else 0)
    assert bill.tax.cgst == bill.tax.sgst == (0 if interstate else D(rate) / 2)


def test_discount_order_and_taxable_service_charge():
    bill = quote(Line(D(100), 18, 3, Discount(D(30))),
                 service_percent=D("10"), bill_discount=Discount(D("10"), "percent"))
    assert bill.subtotal == 300
    assert bill.item_discount == 30 and bill.bill_discount == 27
    assert bill.discount == 57
    assert bill.tax.service_charge == D("24.30")
    assert bill.tax.taxable == D("267.30")
    assert bill.tax.total_tax == D("48.11")
    assert (bill.tax.cgst, bill.tax.sgst) == (D("24.06"), D("24.05"))
    assert bill.grand_total == 315 and bill.round_off == D("-0.41")


def test_inclusive_discount_and_charge():
    bill = quote(Line(D("118"), 18, discount=Discount(D("10"), "percent")),
                 inclusive=True, service_percent=D("10"), round_rupees=False)
    assert bill.tax.service_charge == 9
    assert bill.tax.taxable == 99
    assert bill.tax.total_tax == D("17.82")
    assert bill.grand_total == D("116.82")
    assert bill.round_off == 0


def test_mixed_slab_proration_after_line_discount():
    bill = quote(Line(D("200"), 5, discount=Discount(D("50"), "percent")),
                 Line(D("300"), 12), Line(D("100"), 0),
                 bill_discount=Discount(D("50")), interstate=True, round_rupees=False)
    assert [row.bill_discount for row in bill.lines] == [10, 30, 10]
    assert bill.tax.taxable == 450
    assert bill.tax.igst == D("36.90")
    assert bill.grand_total == D("486.90")


def test_paise_ties_and_zero_balances():
    bill = quote(Line(D(0), 5), *[Line(D(1), 18)] * 3, bill_discount=Discount(D(".02")))
    assert [row.bill_discount for row in bill.lines] == [0, D(".01"), D(".01"), 0]
    free = quote(Line(D("9.99"), 12, discount=Discount(D(100), "percent")),
                 bill_discount=Discount(D(100), "percent"), service_percent=D(5))
    assert free.grand_total == free.tax.total_tax == free.tax.service_charge == 0


def test_gst_disabled_preserves_listed_price():
    bill = quote(Line(D("118"), 18), inclusive=True, gst_enabled=False)
    assert bill.tax.total_tax == bill.lines[0].rate == 0
    assert bill.grand_total == 118


@pytest.mark.parametrize("amount,due", [("1.49", 1), ("1.50", 2), ("0.00", 0)])
def test_final_rounding(amount, due):
    result = quote(Line(D(amount), 0))
    assert result.grand_total == due
    assert result.round_off == due - D(amount)


@pytest.mark.parametrize("line", [
    Line(1.5, 5), Line(D("NaN"), 5), Line(D("Infinity"), 5), Line(D("-1"), 5),
    Line(D(".001"), 5), Line(D(1), 28), Line(D(1), False), Line(D(1), 5, True),
    Line(D(1), 5, 0), Line(D(1), 5, -1), Line(D(1), 5, D("1.5")),
    Line(D(1), 5, discount=Discount(D("1.01"))),
    Line(D(1), 5, discount=Discount(D(101), "percent")),
    Line(D(1), 5, discount=Discount(D(-1))), Line(D(1), 5, discount=Discount(D(1), "bad")),
])
def test_invalid_line(line):
    with pytest.raises(ValueError):
        quote(line)


@pytest.mark.parametrize("kwargs", [
    {"service_percent": D(101)}, {"service_percent": 1.1}, {"inclusive": "no"},
    {"bill_discount": Discount(D("10.01"))}, {"bill_discount": Discount(D("NaN"))},
])
def test_invalid_settings(kwargs):
    with pytest.raises(ValueError):
        quote(Line(D(10), 5), **kwargs)


def test_empty():
    with pytest.raises(ValueError):
        quote()


def test_reconcile_small_values():
    for inclusive in (True, False):
        for cents in range(1, 151):
            lines = [Line(D(cents) / 100, rate, 3) for rate in (0, 5, 12, 18)]
            bill = quote(*lines, inclusive=inclusive, service_percent=D("7.25"),
                         bill_discount=Discount(D("33.33"), "percent"))
            assert sum(r.bill_discount for r in bill.lines) == bill.bill_discount
            assert sum(r.tax.total for r in bill.lines) + bill.round_off == bill.grand_total
            for row in bill.lines:
                base = row.subtotal - row.bill_discount
                assert row.tax.taxable >= 0
                assert abs(row.tax.cgst - row.tax.sgst) <= D(".01")
                if not inclusive:
                    assert row.tax.taxable == base + row.tax.service_charge
                assert row.tax.total == row.tax.taxable + row.tax.total_tax


def test_large_amount_independent_of_ambient_precision():
    with localcontext() as ctx:
        ctx.prec = 6
        bill = quote(Line(D("99999999.99"), 18, 999999))
    assert bill.subtotal == D("99999899990000.01")
