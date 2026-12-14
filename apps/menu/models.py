from django.core.exceptions import PermissionDenied
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models

from apps.tenants.models import TenantQuerySet, TenantRecord
from apps.tenants.context import tenant_id


class Category(TenantRecord):
    name = models.CharField(max_length=80)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="category_per_cafe")
        ]

    def __str__(self):
        return self.name


class PricedRecord(TenantRecord):
    name = models.CharField(max_length=120)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        abstract = True

    def save(self, **kwargs):
        self.bind_tenant()
        if self.parent.tenant_id != self.tenant_id:
            raise PermissionDenied("Menu relationships must stay within one cafe")
        return super().save(**kwargs)


class MenuQuerySet(TenantQuerySet):
    def delete(self):
        count = self.update(archived=True, available=False)
        return count, {self.model._meta.label: count}

    def update(self, **kwargs):
        if {"category", "category_id"} & kwargs.keys():
            raise PermissionDenied("Change categories through validated item edits")
        return super().update(**kwargs)


class MenuManager(models.Manager.from_queryset(MenuQuerySet)):
    def get_queryset(self):
        from apps.tenants.models import ScopedTenantId

        current = tenant_id()
        qs = super().get_queryset()
        return qs.none() if current is None else qs.filter(tenant_id=ScopedTenantId(current))


class MenuItem(PricedRecord):
    objects = MenuManager()
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    code = models.CharField(max_length=20, validators=[RegexValidator(r"^[A-Z0-9_-]+\Z")])
    gst_rate = models.PositiveSmallIntegerField(choices=[(n, f"{n}%") for n in (0, 5, 12, 18)])
    hsn = models.CharField(max_length=8, blank=True, validators=[
        RegexValidator(r"^[0-9]{4}([0-9]{2}){0,2}\Z", "Use 4, 6 or 8 digits.")
    ])
    diet = models.CharField(max_length=7, choices=[("veg", "Veg"), ("non-veg", "Non-veg")])
    description = models.TextField(blank=True, max_length=500)
    image_png = models.BinaryField(blank=True, default=bytes)
    available = models.BooleanField(default=True)
    archived = models.BooleanField(default=False)

    @property
    def parent(self):
        return self.category

    class Meta:
        ordering = ["category", "name", "code"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="menu_code_per_cafe"),
            models.CheckConstraint(condition=models.Q(price__gte=0), name="menu_price_positive"),
            models.CheckConstraint(condition=models.Q(gst_rate__in=[0, 5, 12, 18]), name="menu_gst"),
        ]

    def delete(self, **kwargs):
        self.archived = True
        self.available = False
        self.save(update_fields=["archived", "available"])


class ItemOption(PricedRecord):
    item = models.ForeignKey(MenuItem, related_name="options", on_delete=models.PROTECT)
    kind = models.CharField(max_length=7, choices=[
        ("variant", "Variant (full price)"), ("addon", "Add-on (extra charge)")
    ])

    @property
    def parent(self):
        return self.item

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "item", "kind", "name"], name="item_choice"),
            models.CheckConstraint(condition=models.Q(price__gte=0), name="option_price_positive"),
        ]


class SampleLoad(TenantRecord):
    loaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_sample_load")]
