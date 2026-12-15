from django.conf import settings
from django.db import models

from django.core.exceptions import PermissionDenied
from apps.tenants.models import TenantRecord, TenantManager, TenantQuerySet


class DiningTable(TenantRecord):
    floor = models.CharField(max_length=40)
    code = models.SlugField(max_length=30)
    seats = models.PositiveSmallIntegerField()
    revision = models.PositiveBigIntegerField(default=1)

    class Meta:
        ordering = ["floor", "code"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="dining_code_per_cafe"),
            models.CheckConstraint(condition=models.Q(seats__range=(1, 100)), name="dining_capacity"),
        ]


class HeldOrder(TenantRecord):
    table = models.OneToOneField(DiningTable, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="active_order")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    cart = models.JSONField()
    revision = models.PositiveIntegerField(default=1)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated"]
        indexes = [models.Index(fields=["tenant", "user", "-updated"])]


class BillSequence(TenantRecord):
    year = models.PositiveSmallIntegerField()
    last = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "year"], name="annual_sequence")]


class FinalQuerySet(TenantQuerySet):
    def update(self, **kwargs):
        raise PermissionDenied("Finalized transactions cannot be edited.")

    def delete(self):
        raise PermissionDenied("Finalized transactions cannot be removed.")


class FinalRecord(TenantRecord):
    objects = TenantManager.from_queryset(FinalQuerySet)()

    class Meta:
        abstract = True

    def save(self, **kwargs):
        if not self._state.adding:
            raise PermissionDenied("Finalized transactions cannot be edited.")
        return super().save(**kwargs)

    def delete(self, **kwargs):
        raise PermissionDenied("Finalized transactions cannot be removed.")


class Bill(FinalRecord):
    number = models.CharField(max_length=32)
    checkout_id = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    shift = models.ForeignKey("tenants.Shift", null=True, on_delete=models.PROTECT)
    issued = models.DateTimeField()
    total = models.DecimalField(max_digits=22, decimal_places=2)
    snapshot = models.JSONField()

    class Meta:
        indexes = [models.Index(fields=["tenant", "-issued", "-id"])]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="unique_bill_number"),
            models.UniqueConstraint(fields=["tenant", "checkout_id"], name="unique_checkout"),
            models.CheckConstraint(condition=models.Q(total__gte=0), name="nonnegative_bill"),
        ]


class Payment(FinalRecord):
    bill = models.ForeignKey(Bill, related_name="payments", on_delete=models.PROTECT)
    mode = models.CharField(max_length=4, choices=[("cash", "Cash"), ("upi", "UPI"), ("card", "Card")])
    amount = models.DecimalField(max_digits=22, decimal_places=2)
    tendered = models.DecimalField(max_digits=22, decimal_places=2)
    reference = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["bill", "mode"], name="one_payment_per_mode"),
            models.UniqueConstraint(fields=["tenant", "mode", "reference"],
                                    condition=~models.Q(reference=""), name="unique_payment_reference"),
            models.CheckConstraint(condition=models.Q(amount__gte=0, tendered__gte=models.F("amount")),
                                   name="valid_payment_amount"),
        ]

    def save(self, **kwargs):
        self.bind_tenant()
        if self.tenant_id != self.bill.tenant_id:
            raise PermissionDenied
        return super().save(**kwargs)

    @property
    def change(self):
        return self.tendered - self.amount


class BillAdjustment(FinalRecord):
    """One immutable approval per bill revision, stored apart from the paid sale."""

    class Kind(models.TextChoices):
        CANCEL = "cancel", "Cancellation"
        REFUND = "refund", "Refund"

    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, related_name="adjustments")
    revision = models.PositiveIntegerField()
    kind = models.CharField(max_length=6, choices=Kind)
    amount = models.DecimalField(max_digits=22, decimal_places=2)
    reason = models.CharField(max_length=300, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    approver_name = models.CharField(max_length=150)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [
            models.UniqueConstraint(fields=["bill", "revision"], name="one_approval_per_revision"),
            models.UniqueConstraint(fields=["bill"], condition=models.Q(kind="cancel"),
                                    name="one_cancellation_per_bill"),
            models.CheckConstraint(
                condition=(models.Q(kind="cancel", amount=0, revision=1) & ~models.Q(reason=""))
                | models.Q(kind="refund", amount__gt=0),
                name="valid_adjustment",
            ),
        ]

    def save(self, **kwargs):
        self.bind_tenant()
        if self.bill.tenant_id != self.tenant_id:
            raise PermissionDenied
        return super().save(**kwargs)


class OfflineSale(FinalRecord):
    """Durable acknowledgement for a locally queued sale, written with its bill."""
    bill = models.OneToOneField(Bill, on_delete=models.PROTECT)
    payload_hash = models.CharField(max_length=64)
    device_time = models.DateTimeField()
