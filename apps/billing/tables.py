from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from apps.tenants.models import AuditEvent
from .models import DiningTable, HeldOrder
from .services.history import APPROVERS
from .services.tables import lock_cafe


class TableForm(forms.Form):
    floor = forms.CharField(max_length=40, initial="Main")
    code = forms.SlugField(max_length=30, label="Table code",
                           help_text="Unique across the cafe. Use letters, digits, hyphens or underscores.")
    seats = forms.IntegerField(min_value=1, max_value=100, initial=4)
    revision = forms.IntegerField(widget=forms.HiddenInput, required=False)

    def clean_code(self):
        return self.cleaned_data["code"].upper()


@never_cache
@require_safe
def board(request):
    tables = list(DiningTable.objects.all())
    orders = {o.table_id: o for o in HeldOrder.objects.filter(table__isnull=False).select_related("user")}
    for table in tables:
        table.order = orders.get(table.pk)
        if table.order:
            table.units = sum(row["qty"] for row in table.order.cart["lines"])
    return render(request, "billing/tables.html", {
        "tables": tables, "occupied": len(orders), "free": len(tables) - len(orders),
        "manage": request.member.role in APPROVERS,
        "writable": request.subscription.status != "expired",
    })


@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit(request, pk=None):
    if request.member.role not in APPROVERS:
        raise PermissionDenied
    slug = request.tenant.slug
    if request.method == "POST":
        lock_cafe()
    table = get_object_or_404(DiningTable.objects.all(), pk=pk) if pk else DiningTable()
    action = request.POST.get("action", "save")
    order = HeldOrder.objects.filter(table=table).first() if pk else None
    if request.method == "POST" and pk:
        if request.POST.get("revision") != str(table.revision):
            messages.error(request, "Table changed. Check the current order and retry.")
            return redirect("tables", slug)
        if action == "takeover" and order:
            changed = HeldOrder.objects.filter(pk=order.pk, table=table, revision=order.revision).update(
                user=request.user, revision=order.revision + 1)
            if changed:
                table.revision += 1
                table.save()
                AuditEvent.objects.create(actor_id=request.user.pk, action="table.takeover",
                                          subject_id=pk, detail=f"{table.code} · order #{order.pk}")
                return redirect(reverse("pos", args=[slug]) + f"?resume={order.pk}")
        if order or action == "takeover":
            messages.error(request, "Check the active order. Only available tables can be edited.")
            return redirect("tables", slug)
        if action == "remove":
            table.delete()
            AuditEvent.objects.create(actor_id=request.user.pk, action="table.remove",
                                      subject_id=pk, detail=table.code)
            return redirect("tables", slug)
    form = TableForm(request.POST if request.method == "POST" else None, initial={
        key: getattr(table, key) for key in TableForm.base_fields
    } if pk else {})
    if form.is_valid():
        data = form.cleaned_data
        if action != "save":
            form.add_error(None, "Unknown action.")
        elif DiningTable.objects.exclude(pk=pk).filter(code=data["code"]).exists():
            form.add_error("code", "This code is already in use.")
        elif HeldOrder.objects.filter(table__isnull=True, cart__mode="table").exists():
            form.add_error(None, "Finish or reassign existing manual table holds before configuring tables.")
        else:
            table.code, table.seats = data["code"], data["seats"]
            table.floor = " ".join(data["floor"].split())
            if pk:
                table.revision += 1
            table.save()
            AuditEvent.objects.create(action="table.edit" if pk else "table.add",
                                      actor_id=request.user.pk, subject_id=table.pk,
                                      detail=f"{table.floor} · {table.code} · {table.seats} seats")
            return redirect("tables", slug)
    for field in form.fields.values():
        field.widget.attrs["class"] = "form-control"
    return render(request, "billing/table_form.html", {"form": form, "table": table})
