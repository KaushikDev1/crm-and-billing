from django.db.models import F

from apps.tenants.context import tenant_id
from apps.tenants.models import Tenant
from ..models import DiningTable, HeldOrder


def lock_cafe():
    # Match the checkout lock order before changing assignments or the floor plan.
    Tenant.objects.select_for_update().get(pk=tenant_id())


def assignment(cart, hold_id=None):
    if cart["mode"] != "table" or not DiningTable.objects.exists():
        return None
    table = DiningTable.objects.filter(code=cart["table"]).first()
    if table is None:
        raise ValueError("Choose a configured table.")
    if HeldOrder.objects.filter(table=table).exclude(pk=hold_id).exists():
        raise ValueError("Table occupied. Resume the active order from Tables.")
    return [table.pk, table.revision]


def advance(assignment):
    if assignment:
        DiningTable.objects.filter(pk=assignment[0]).update(revision=F("revision") + 1)
