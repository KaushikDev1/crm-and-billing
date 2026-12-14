from django.conf import settings
from django.db import models

from apps.tenants.models import TenantRecord


class HeldOrder(TenantRecord):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    cart = models.JSONField()
    revision = models.PositiveIntegerField(default=1)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated"]
        indexes = [models.Index(fields=["tenant", "user", "-updated"])]
