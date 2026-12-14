from django.conf import settings
from django.db import models

from django.core.exceptions import PermissionDenied
from apps.tenants.models import TenantRecord, TenantManager, TenantQuerySet


class HeldOrder(TenantRecord):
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
