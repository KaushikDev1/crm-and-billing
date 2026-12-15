from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, DecimalField, Exists, F, OuterRef, Sum, Value, When
from django.db.models.functions import Coalesce, Round
from django.shortcuts import get_object_or_404

from apps.tenants.models import AuditEvent, Membership
from ..models import Bill, BillAdjustment

APPROVERS = (Membership.Role.OWNER, Membership.Role.MANAGER)
STATUS = {"paid": "Paid", "partial": "Partially refunded", "refunded": "Refunded",
          "cancelled": "Cancelled"}


def visible_bills(request, *, receipt=False):
    bills = Bill.objects.all()
    if request.member.role in APPROVERS:
        return bills
    if request.member.role != Membership.Role.CASHIER:
        raise PermissionDenied
    own = bills.filter(cashier=request.user, shift__closed__isnull=True)
    # Checkout can issue a receipt even when there is no open shift.
    return own if receipt else own.filter(shift__isnull=False)


def with_status(bills):
    adjustments = BillAdjustment.objects.filter(bill_id=OuterRef("pk"))
    refunds = (adjustments.filter(kind="refund").order_by().values("bill_id")
               .annotate(amount=Sum("amount")).values("amount"))
    money = DecimalField(max_digits=22, decimal_places=2)
    # A payment filter must not multiply refunds on split tenders.
    return bills.annotate(
        cancelled=Exists(adjustments.filter(kind="cancel")),
        refunded=Coalesce(Round(refunds, 2), Value(Decimal("0.00")), output_field=money),
    ).annotate(
        status=Case(
            When(cancelled=True, then=Value("cancelled")),
            When(refunded__gt=0, refunded__gte=F("total"), then=Value("refunded")),
            When(refunded__gt=0, then=Value("partial")),
            default=Value("paid"),
        ),
        remaining=Case(When(cancelled=True, then=Value(Decimal("0.00"))),
                       default=F("total") - F("refunded"), output_field=money),
    )


@transaction.atomic
def approve(*, actor, bill_id, revision, kind, amount, reason):
    """Serialize approval and check the exact state the approver reviewed."""
    member = Membership.objects.select_for_update().filter(
        user=actor, user__is_active=True, is_active=True, role__in=APPROVERS
    ).first()
    if not member:
        raise PermissionDenied
    bill = get_object_or_404(Bill.objects.select_for_update(), pk=bill_id)
    prior = bill.adjustments.all()
    if prior.count() != revision:
        raise ValidationError("This bill changed. Reload it before approving another action.")
    if prior.filter(kind="cancel").exists():
        raise ValidationError("This bill is already cancelled.")
    reason = reason.strip()
    if kind == "cancel":
        if revision:
            raise ValidationError("A refunded bill cannot be cancelled.")
        if not reason:
            raise ValidationError("A cancellation reason is required.")
        amount = Decimal("0.00")
    elif kind == "refund":
        balance = bill.total - sum(prior.values_list("amount", flat=True), Decimal("0.00"))
        if not amount or amount <= 0 or amount > balance:
            raise ValidationError(f"Refund must be positive and cannot exceed INR {balance:.2f}.")
    else:
        raise ValidationError("Invalid action.")
    entry = BillAdjustment(bill=bill, revision=revision + 1, kind=kind, amount=amount,
                           reason=reason, approved_by=actor, approver_name=actor.username)
    entry.bind_tenant()
    entry.full_clean()
    entry.save()
    AuditEvent.objects.create(action="bill." + kind, actor_id=actor.pk, subject_id=bill.pk,
                              detail=f"{bill.number} · INR {bill.total if kind == 'cancel' else entry.amount:.2f}")
    return entry
