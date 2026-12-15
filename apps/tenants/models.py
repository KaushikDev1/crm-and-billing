from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.validators import RegexValidator
from django.db import models, transaction

from .context import check_tenant, tenant_id


class Tenant(models.Model):
    """Platform directory. A directory entry alone never grants access."""

    name = models.CharField(max_length=150)
    slug = models.SlugField(
        unique=True,
        validators=[RegexValidator(r"^[a-z0-9]+(-[a-z0-9]+)*\Z",
                                   "Use lowercase words separated by hyphens.")],
    )
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    @transaction.atomic
    def save(self, *args, **kwargs):
        self.full_clean()
        creating = self._state.adding
        super().save(*args, **kwargs)
        if creating:
            from apps.subscriptions.models import Plan, Subscription
            from .context import tenant_scope

            with tenant_scope(self):
                Plan.objects.get_or_create(name="Basic", defaults={
                    "price_inr": 499, "max_staff": 5, "max_bills": 1000,
                })
                Subscription.objects.create()


class TenantQuerySet(models.QuerySet):
    def update(self, **kwargs):
        if {"tenant", "tenant_id", "pk", self.model._meta.pk.name} & kwargs.keys():
            raise PermissionDenied("Cannot reassign tenant or identity")
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        # Conflict updates can target another tenant's primary key.
        if args or kwargs.get("update_conflicts"):
            raise PermissionDenied("Use plain inserts with named options")
        objs = list(objs)
        for obj in objs:
            obj.bind_tenant()
        return super().bulk_create(objs, **kwargs)


class ScopedTenantId(models.Value):
    """Recheck lazy SQL when evaluated outside the originating request."""

    def as_sql(self, compiler, connection):
        check_tenant(self.value)
        return super().as_sql(compiler, connection)


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    def get_queryset(self):
        qs = super().get_queryset()
        current = tenant_id()
        return qs.none() if current is None else qs.filter(tenant_id=ScopedTenantId(current))


class TenantRecord(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    objects = TenantManager()

    class Meta:
        abstract = True

    def bind_tenant(self):
        if self._state.adding and self.tenant_id is None:
            self.tenant_id = tenant_id()
        check_tenant(self.tenant_id)

    def save(self, *, force_insert=False, force_update=False, using=None, update_fields=None):
        self.bind_tenant()
        if self._state.adding:
            # A supplied primary key must never turn an insert into an update.
            force_insert = True
        else:
            if not type(self).objects.using(using).filter(pk=self.pk).exists():
                raise PermissionDenied("Record outside this tenant")
            force_update = True
        return super().save(force_insert=force_insert, force_update=force_update,
                            using=using, update_fields=update_fields)

    def delete(self, using=None, keep_parents=False):
        check_tenant(self.tenant_id)
        return type(self).objects.using(using).filter(pk=self.pk).delete()


class Membership(TenantRecord):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="memberships")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], name="unique_tenant_user")
        ]

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        MANAGER = "manager", "Manager"
        CASHIER = "cashier", "Cashier"

    role = models.CharField(max_length=10, choices=Role, default=Role.CASHIER)
    pin_hash = models.CharField(max_length=128, blank=True, editable=False)

    @property
    def assignable_roles(self):
        return {
            self.Role.OWNER: (self.Role.MANAGER, self.Role.CASHIER),
            self.Role.MANAGER: (self.Role.CASHIER,),
        }.get(self.role, ())

    def pin_stamp(self):
        from django.utils.crypto import salted_hmac
        return salted_hmac("cafe.pin", f"{self.pk}:{self.pin_hash}:{self.user.password}:{self.role}").hexdigest()


class Shift(TenantRecord):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    opened = models.DateTimeField(auto_now_add=True)
    closed = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], condition=models.Q(closed=None),
                                    name="one_open_shift")
        ]


class AuditQuerySet(TenantQuerySet):
    def update(self, **kwargs):
        raise PermissionDenied("Audit events are append-only.")

    def delete(self):
        raise PermissionDenied("Audit events are append-only.")


class AuditEvent(TenantRecord):
    objects = TenantManager.from_queryset(AuditQuerySet)()
    detail = models.CharField(max_length=200, blank=True)

    actor_id = models.PositiveBigIntegerField(null=True)
    action = models.CharField(max_length=40)
    subject_id = models.PositiveBigIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)


    class Meta:
        indexes = [
            models.Index(fields=["tenant", "-created_at", "-id"]),
            models.Index(fields=["tenant", "action", "-created_at"]),
        ]

    def save(self, **kwargs):
        if not self._state.adding:
            raise PermissionDenied("Audit events are append-only.")
        return super().save(**kwargs)


class CafeSettings(TenantRecord):
    business_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=16)
    address = models.TextField(max_length=500, blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    fssai = models.CharField(max_length=14, blank=True)
    logo_png = models.BinaryField(blank=True, default=bytes)
    gst_enabled = models.BooleanField(default=False)
    gst_rate = models.PositiveSmallIntegerField(
        choices=[(rate, f"{rate}%") for rate in (0, 5, 12, 18)], default=5
    )
    inclusive = models.BooleanField(default=True)
    service_charge = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    printer = models.CharField(max_length=2, default="80", choices=[
        ("58", "58 mm thermal"), ("80", "80 mm thermal"), ("A4", "A4 PDF")
    ])
    footer = models.CharField(max_length=250, blank=True)
    sample_menu = models.BooleanField(default=False)
    complete = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="one_settings_per_cafe"),
            models.CheckConstraint(condition=models.Q(service_charge__range=(0, 100)),
                                   name="valid_service_charge"),
            models.CheckConstraint(condition=models.Q(gst_enabled=False) | ~models.Q(gstin=""),
                                   name="gst_requires_registration"),
        ]
