from datetime import timedelta

from django.db import models
from django.utils import timezone

from apps.tenants.models import TenantRecord


class Plan(models.Model):
    name = models.CharField(max_length=32, primary_key=True)
    price_inr = models.PositiveIntegerField()
    max_staff = models.PositiveIntegerField()
    max_bills = models.PositiveIntegerField()


def trial_end():
    return timezone.now() + timedelta(days=14)


class Subscription(TenantRecord):
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, default="Basic")
    ends_at = models.DateTimeField(default=trial_end)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_subscription_per_cafe")]

    @property
    def status(self):
        if timezone.now() >= self.ends_at:
            return "expired"
        return "active" if self.revision else "trial"


class SubscriptionPayment(TenantRecord):
    reference = models.CharField(max_length=64, unique=True)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    amount_inr = models.PositiveIntegerField()
    created = models.DateTimeField(auto_now_add=True)
    ends_at = models.DateTimeField()
