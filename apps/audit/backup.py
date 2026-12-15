"""Versioned, tenant-scoped business data snapshot."""
import base64
import hashlib
import json
from zipfile import ZIP_DEFLATED, ZipFile

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.utils import timezone

from apps.billing.models import Bill, BillAdjustment, BillSequence, DiningTable, HeldOrder, OfflineSale, Payment
from apps.menu.models import Category, ItemOption, MenuItem, SampleLoad
from apps.reports.models import ReportExport
from apps.subscriptions.models import Plan, Subscription, SubscriptionPayment
from apps.tenants.context import check_tenant
from apps.tenants.models import AuditEvent, CafeSettings, Membership, Shift, Tenant


def tables(cafe):
    yield "cafe", Tenant.objects.filter(pk=cafe.pk).values("id", "slug", "name", "is_active")
    yield "staff", Membership.objects.values(
        "id", "tenant_id", "role", "is_active", "user_id", "user__username",
        "user__first_name", "user__last_name", "user__email",
    )
    plans = set(Subscription.objects.values_list("plan_id", flat=True))
    plans.update(SubscriptionPayment.objects.values_list("plan_id", flat=True))
    yield "plans", Plan.objects.filter(pk__in=plans).values()
    for model in (CafeSettings, Shift, Category, MenuItem, ItemOption, SampleLoad,
                  DiningTable, HeldOrder, BillSequence, Bill, Payment, OfflineSale, BillAdjustment, AuditEvent,
                  Subscription, SubscriptionPayment, ReportExport):
        yield model._meta.model_name, model.objects.values()


def encode(row):
    for key, value in row.items():
        if isinstance(value, (memoryview, bytes)):
            row[key] = {"base64": base64.b64encode(value).decode("ascii")}
    return (json.dumps(row, cls=DjangoJSONEncoder, ensure_ascii=False) + "\n").encode()


def snapshot(cafe, output, actor=None):
    check_tenant(cafe.pk)
    outer = not connection.in_atomic_block
    with transaction.atomic():
        if outer and connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        manifest = {"version": 1, "cafe": cafe.slug, "created": timezone.now().isoformat(), "files": {}}
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            for name, rows in tables(cafe):
                filename = name + ".jsonl"
                digest = hashlib.sha256()
                count = 0
                with archive.open(filename, "w", force_zip64=True) as target:
                    for row in rows.order_by("pk").iterator(chunk_size=16):
                        data = encode(row)
                        target.write(data)
                        digest.update(data)
                        count += 1
                manifest["files"][filename] = {"rows": count, "sha256": digest.hexdigest()}
            archive.writestr("manifest.json", json.dumps(manifest, indent=2))
        AuditEvent.objects.create(action="backup.create", actor_id=actor,
                                  detail="Owner download" if actor else "Management command")
