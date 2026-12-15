import csv
from datetime import datetime, time, timedelta
from tempfile import TemporaryFile

from django import forms
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import FileResponse, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from apps.billing.history import safe_cell
from apps.tenants.models import AuditEvent, Membership
from .backup import snapshot


class Filters(forms.Form):
    start = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    action = forms.ChoiceField(required=False)
    actor = forms.ChoiceField(required=False)
    subject = forms.IntegerField(required=False, min_value=1, max_value=2**63-1, label="Subject ID")
    q = forms.CharField(required=False, max_length=100, label="Detail contains")

    def __init__(self, params, names):
        super().__init__(params)
        actions = AuditEvent.objects.order_by("action").values_list("action", flat=True).distinct()
        self.fields["action"].choices = [("", "All actions"), *((a, a) for a in actions)]
        self.fields["actor"].choices = [("", "Everyone"), ("none", "System / unknown"), *names.items()]
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select" if isinstance(field, forms.ChoiceField) else "form-control"

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start and end and start > end:
            raise forms.ValidationError("Start must be on or before end.")
        if any(d and d.year in (1, 9999) for d in (start, end)):
            raise forms.ValidationError("Use years 2 to 9998.")
        return data

    def events(self):
        data = self.cleaned_data
        rows = AuditEvent.objects.order_by("-created_at", "-pk")
        if data["start"]:
            rows = rows.filter(created_at__gte=timezone.make_aware(datetime.combine(data["start"], time.min)))
        if data["end"]:
            until = datetime.combine(data["end"] + timedelta(days=1), time.min)
            rows = rows.filter(created_at__lt=timezone.make_aware(until))
        if data["action"]:
            rows = rows.filter(action=data["action"])
        if data["actor"]:
            rows = rows.filter(actor_id=None if data["actor"] == "none" else int(data["actor"]))
        if data["subject"]:
            rows = rows.filter(subject_id=data["subject"])
        if data["q"]:
            rows = rows.filter(detail__icontains=data["q"])
        return rows


def owner(request):
    if request.member.role != "owner" or request.session.get("pin_member"):
        raise PermissionDenied


def actor_name(event, names):
    if not event.actor_id:
        return "System / unknown"
    return names.get(event.actor_id, f"User #{event.actor_id}")


@never_cache
@require_safe
def dashboard(request):
    owner(request)
    names = dict(Membership.objects.order_by("user__username").values_list("user_id", "user__username"))
    form = Filters(request.GET, names)
    if not form.is_valid():
        return render(request, "audit/dashboard.html", {"form": form}, status=400)
    events = form.events()
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="audit.csv"'
        writer = csv.writer(response)
        writer.writerow(["Event ID", "Time IST", "Actor ID", "Actor", "Action", "Subject ID", "Detail"])
        for row in events.iterator():
            writer.writerow([row.pk, timezone.localtime(row.created_at).isoformat(), row.actor_id,
                             safe_cell(actor_name(row, names)), safe_cell(row.action),
                             row.subject_id, safe_cell(row.detail)])
        return response
    page = Paginator(events, 25).get_page(request.GET.get("page"))
    for event in page:
        event.actor = actor_name(event, names)
    return render(request, "audit/dashboard.html", {"form": form, "page": page})


@never_cache
@require_POST
def backup(request):
    owner(request)
    output = TemporaryFile()
    try:
        snapshot(request.tenant, output, request.user.pk)
        output.seek(0)
        return FileResponse(output, as_attachment=True, filename=f"{request.tenant.slug}-backup.zip")
    except Exception:
        output.close()
        raise
