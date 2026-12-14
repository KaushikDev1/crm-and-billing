"""Reconcile sales by local invoice date with the current adjustment ledger."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.billing.models import Bill
from apps.billing.services.history import with_status
from apps.billing.services.tax import ZERO, money


@dataclass
class Sales:
    issued: int = 0
    cancelled: int = 0
    cancelled_amount: Decimal = ZERO
    billed: Decimal = ZERO
    refunds: Decimal = ZERO
    discount: Decimal = ZERO
    gst: Decimal = ZERO

    def add(self, bill):
        self.issued += 1
        if bill.cancelled:
            self.cancelled += 1
            self.cancelled_amount += bill.total
            return
        self.billed += bill.total
        self.refunds += bill.refunded
        self.discount += Decimal(bill.snapshot["discount"])
        self.gst += Decimal(bill.snapshot["gst"])

    @property
    def bills(self):
        return self.issued - self.cancelled

    @property
    def net(self):
        return money(self.billed - self.refunds)

    @property
    def average(self):
        return money(self.net / self.bills) if self.bills else ZERO


@dataclass
class Breakdown:
    units: int = 0
    amount: Decimal = ZERO

    def add(self, units, amount):
        self.units += units
        self.amount += Decimal(amount)


@dataclass
class Report:
    start: date
    end: date
    interval: str
    total: Sales = field(default_factory=Sales)
    periods: dict = field(default_factory=lambda: defaultdict(Sales))
    cashiers: dict = field(default_factory=lambda: defaultdict(Sales))
    shifts: dict = field(default_factory=lambda: defaultdict(Sales))
    payments: dict = field(default_factory=lambda: defaultdict(Breakdown))
    items: dict = field(default_factory=lambda: defaultdict(Breakdown))
    categories: dict = field(default_factory=lambda: defaultdict(Breakdown))

    @property
    def chart(self):
        return {"labels": list(self.periods), "net": [str(s.net) for s in self.periods.values()],
                "billed": [str(s.billed) for s in self.periods.values()]}


def period_label(day, interval):
    if interval == "day":
        return day.isoformat()
    if interval == "week":
        return (day - timedelta(days=day.weekday())).isoformat()
    if interval == "month":
        return day.strftime("%Y-%m")
    raise ValueError("Unknown reporting interval")


def sales_report(start, end, interval):
    report = Report(start, end, interval)
    # Zero-fill normal reporting windows. For very long ranges show active periods only.
    if (end - start).days <= 730:
        for offset in range((end - start).days + 1):
            label = period_label(start + timedelta(days=offset), interval)
            report.periods.setdefault(label, Sales())

    since = timezone.make_aware(datetime.combine(start, time.min))
    until = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min))
    bills = Bill.objects.filter(issued__gte=since, issued__lt=until)
    rows = with_status(bills).order_by("issued", "pk").prefetch_related("payments")
    for bill in rows.iterator(chunk_size=200):
        snapshot = bill.snapshot
        day = timezone.localdate(bill.issued)
        cashier = snapshot["cashier"]
        shift = f"#{bill.shift_id}" if bill.shift_id else "No shift"
        report.total.add(bill)
        report.periods[period_label(day, interval)].add(bill)
        report.cashiers[cashier].add(bill)
        report.shifts[f"{shift} · {cashier}"].add(bill)
        if bill.cancelled:
            continue
        for payment in bill.payments.all():
            report.payments[payment.mode.upper()].add(1, payment.amount)
        for line in snapshot["lines"]:
            label = f"{line['name']} ({line['code']})"
            report.items[label].add(line["qty"], line["total"])
            report.categories[line["category"]].add(line["qty"], line["total"])
    return report
