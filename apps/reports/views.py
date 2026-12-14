from datetime import timedelta

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe
from kombu.exceptions import OperationalError

from apps.billing.services.history import APPROVERS
from .exports import NOTES, csv_bytes, metrics, pdf_bytes, sections
from .models import ReportExport
from .sales import sales_report
from .tasks import prepare_report


class ReportForm(forms.Form):
    start = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    interval = forms.ChoiceField(choices=ReportExport._meta.get_field("interval").choices)

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start and end:
            if start > end:
                raise forms.ValidationError("Start must be on or before the end date.")
            if start.year == 1 or end.year == 9999:
                raise forms.ValidationError("Choose dates between years 2 and 9998.")
        return data


def check_access(request):
    if request.member.role not in APPROVERS:
        raise PermissionDenied


def download(data, ext, start, end):
    mime = "application/pdf" if ext == "pdf" else "text/csv; charset=utf-8"
    result = HttpResponse(data, content_type=mime)
    result["Content-Disposition"] = f'attachment; filename="sales-{start}-{end}.{ext}"'
    return result


def queue(request, period):
    action = request.POST.get("action")
    if action not in ("queue", "email"):
        return HttpResponse("Invalid action", status=400)
    recipient = request.user.email if action == "email" else ""
    if action == "email" and not recipient:
        return HttpResponse("Set your email first.", status=400)
    job = ReportExport.objects.create(owner=request.user, recipient=recipient, **period)
    try:
        prepare_report.delay(request.tenant.pk, job.pk)
    except OperationalError:
        ReportExport.objects.filter(pk=job.pk, state="queued").update(state="failed")
        messages.error(request, "Queue unavailable. You can still download a PDF directly.")
    return redirect(reverse("reports", args=[request.tenant.slug]) + "?" + request.GET.urlencode())


@never_cache
@require_http_methods(["GET", "POST"])
def dashboard(request):
    check_access(request)
    today = timezone.localdate()
    presets = [
        ("Today", today), ("This week", today - timedelta(days=today.weekday())),
        ("This month", today.replace(day=1)), ("7 days", today - timedelta(days=6)),
        ("30 days", today - timedelta(days=29)),
    ]
    params = request.GET.copy()
    params.setdefault("start", presets[-2][1].isoformat())
    params.setdefault("end", today.isoformat())
    params.setdefault("interval", "day")
    form = ReportForm(params)
    context = {"form": form, "presets": presets, "today": today}
    if not form.is_valid():
        return render(request, "reports/dashboard.html", context, status=400)
    period = form.cleaned_data
    if request.method == "POST":
        return queue(request, period)
    report = sales_report(**period)
    fmt = request.GET.get("format")
    if fmt in ("csv", "pdf"):
        writer = csv_bytes if fmt == "csv" else pdf_bytes
        return download(writer(report, request.tenant.name), fmt, report.start, report.end)

    context.update(report=report, metrics=metrics(report.total), sections=list(sections(report)),
                   notes=NOTES, jobs=ReportExport.objects.filter(owner=request.user).defer("pdf")[:5])
    return render(request, "reports/dashboard.html", context)


@never_cache
@require_safe
def job_pdf(request, pk):
    check_access(request)
    job = get_object_or_404(ReportExport, owner=request.user, pk=pk, state="ready")
    return download(bytes(job.pdf), "pdf", job.start, job.end)
