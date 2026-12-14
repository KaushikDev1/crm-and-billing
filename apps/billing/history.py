import csv
from datetime import datetime, time, timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .models import BillAdjustment, Payment
from .services.history import APPROVERS, STATUS, approve, visible_bills, with_status


class HistoryFilter(forms.Form):
    q = forms.CharField(required=False, max_length=64, label="Bill number or phone",
                        widget=forms.TextInput(attrs={"placeholder": "Search bills"}))
    start = forms.DateField(required=False, label="From", widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(required=False, label="Through", widget=forms.DateInput(attrs={"type": "date"}))
    payment = forms.ChoiceField(required=False, choices=[
        ("", "Any payment"), ("cash", "Cash"), ("upi", "UPI"), ("card", "Card"), ("split", "Split")
    ])
    cashier = forms.ChoiceField(required=False)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *STATUS.items()])

    def __init__(self, data, bills):
        super().__init__(data)
        names = bills.order_by("cashier__username").values_list("cashier_id", "cashier__username")
        self.fields["cashier"].choices = [("", "All cashiers"), *names.distinct()]

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start and end and start > end:
            raise ValidationError("Start date must be on or before the end date.")
        if any(day and day.year in (1, 9999) for day in (start, end)):
            raise ValidationError("Choose dates between years 2 and 9998.")
        return data

    def apply(self, bills):
        data = self.cleaned_data
        if data["q"]:
            bills = bills.filter(Q(number__icontains=data["q"]) |
                                 Q(snapshot__customer_phone__icontains=data["q"]))
        if data["start"]:
            start = datetime.combine(data["start"], time.min)
            bills = bills.filter(issued__gte=timezone.make_aware(start))
        if data["end"]:
            end = datetime.combine(data["end"] + timedelta(days=1), time.min)
            bills = bills.filter(issued__lt=timezone.make_aware(end))
        if data["cashier"]:
            bills = bills.filter(cashier_id=data["cashier"])
        if data["payment"]:
            parts = Payment.objects.filter(bill_id=OuterRef("pk"))
            if data["payment"] == "split":
                parts = parts.values("bill_id").annotate(n=Count("pk")).filter(n__gt=1)
            else:
                parts = parts.filter(mode=data["payment"])
            bills = bills.filter(Exists(parts))
        if data["status"]:
            bills = bills.filter(status=data["status"])
        return bills


def safe_cell(value):
    # Avoid opening user-controlled values as spreadsheet formulae.
    text = str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def export_csv(bills):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="bill-history.csv"'
    writer = csv.writer(response)
    writer.writerow(["Bill number", "Issued (local)", "Cashier", "Customer", "Phone", "Payment",
                     "Status", "Original INR", "Refunded INR", "Net INR"])
    for bill in bills.iterator(chunk_size=250):
        s = bill.snapshot
        writer.writerow([
            safe_cell(bill.number), timezone.localtime(bill.issued).isoformat(),
            safe_cell(s["cashier"]), safe_cell(s["customer"]), safe_cell(s["customer_phone"]),
            " + ".join(p.mode.upper() for p in bill.payments.all()), STATUS[bill.status],
            f"{bill.total:.2f}", f"{bill.refunded:.2f}", f"{bill.remaining:.2f}",
        ])
    return response


@never_cache
@require_safe
def history(request):
    manager = request.member.role in APPROVERS
    export = request.GET.get("format") == "csv"
    if export and not manager:
        raise PermissionDenied
    scoped = visible_bills(request)
    form = HistoryFilter(request.GET, scoped)
    page = None
    if form.is_valid():
        results = form.apply(with_status(scoped)).order_by("-issued", "-pk").prefetch_related("payments")
        if export:
            return export_csv(results)
        page = Paginator(results, 20).get_page(request.GET.get("page"))
    return render(request, "billing/history.html", {
        "form": form, "page": page, "manager": manager,
    }, status=200 if page is not None else 400)


class ApprovalForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    kind = forms.ChoiceField(choices=BillAdjustment.Kind.choices, widget=forms.HiddenInput)
    amount = forms.DecimalField(max_digits=22, decimal_places=2, min_value=Decimal("0.01"),
                                required=False, label="Refund amount (₹)")
    reason = forms.CharField(required=False, max_length=300, widget=forms.Textarea(attrs={"rows": 2}))
    confirm = forms.BooleanField(label="I approve this action")

    def clean(self):
        data = super().clean()
        if data.get("kind") == "cancel" and not data.get("reason"):
            self.add_error("reason", "Enter a cancellation reason.")
        if data.get("kind") == "refund" and not data.get("amount"):
            self.add_error("amount", "Enter the amount to refund.")
        return data


@never_cache
@require_http_methods(["GET", "POST"])
def detail(request, pk):
    manager = request.member.role in APPROVERS
    if request.method == "POST" and not manager:
        raise PermissionDenied
    bill = get_object_or_404(with_status(visible_bills(request)), pk=pk)
    entries = list(bill.adjustments.all())
    form = ApprovalForm(request.POST if request.method == "POST" else None,
                        initial={"revision": len(entries)})
    if form.is_valid():
        try:
            approve(actor=request.user, bill_id=pk, **{
                field: form.cleaned_data[field] for field in ("kind", "amount", "reason", "revision")
            })
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        except IntegrityError:
            form.add_error(None, "An approval already exists. Reload this bill.")
        else:
            messages.success(request, "Approval recorded. No funds were transferred.")
            return redirect("bill_detail", request.tenant.slug, pk)
    return render(request, "billing/detail.html", {
        "bill": bill, "status": STATUS[bill.status], "entries": entries, "form": form,
        "can_cancel": manager and bill.status == "paid",
        "can_refund": manager and bill.remaining > 0,
    }, status=400 if form.is_bound else 200)
