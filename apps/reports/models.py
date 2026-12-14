from django.conf import settings
from django.db import models

from apps.tenants.models import TenantRecord


class ReportExport(TenantRecord):
    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Preparing"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    start = models.DateField()
    end = models.DateField()
    interval = models.CharField(max_length=5, choices=[
        ("day", "Daily"), ("week", "Weekly"), ("month", "Monthly")
    ])
    recipient = models.EmailField(blank=True)
    state = models.CharField(max_length=8, choices=State, default=State.QUEUED)
    pdf = models.BinaryField(blank=True, default=bytes)
    created = models.DateTimeField(auto_now_add=True)
    emailed = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created", "-pk"]
        indexes = [models.Index(fields=["tenant", "owner", "-created"])]
