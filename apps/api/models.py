from django.db import models

from apps.tenants.models import Membership, TenantRecord


class AccessToken(TenantRecord):
    member = models.OneToOneField(Membership, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, unique=True)
    stamp = models.CharField(max_length=64)
    expires = models.DateTimeField()
