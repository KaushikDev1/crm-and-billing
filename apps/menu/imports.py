import csv
from io import StringIO

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.tenants.models import AuditEvent
from .forms import CategoryForm, ItemForm, PriceForm
from .models import Category, MenuItem


COLUMNS = ["category", "code", "name", "price", "gst_rate", "diet", "hsn", "description"]
PRICE_COLUMNS = ["code", "price"]


def checked(form, line):
    if not form.is_valid():
        errors = " ".join(f"{key}: {msg}" for key, msgs in form.errors.items() for msg in msgs)
        raise ValidationError(f"Row {line} — {errors}")
    return form


@transaction.atomic
def import_csv(upload, actor, prices=False):
    if upload.size > 1024 * 1024:
        raise ValidationError("File exceeds 1 MB.")
    rows = csv.reader(StringIO(upload.read().decode("utf-8-sig"), newline=""), strict=True)
    fields = PRICE_COLUMNS if prices else COLUMNS
    if next(rows, []) != fields:
        raise ValidationError("Expected header: " + ",".join(fields))
    seen = set()
    for line, values in enumerate(rows, 2):
        if len(values) != len(fields) or line > 501 or any("\0" in v for v in values):
            raise ValidationError(f"Row {line} — invalid columns, data or row limit.")
        data = dict(zip(fields, (v.strip() for v in values)))
        code = data["code"].upper()
        if code in seen:
            raise ValidationError(f"Row {line} — duplicate code.")
        seen.add(code)
        if prices:
            item = MenuItem.objects.select_for_update().filter(code=code, archived=False).first()
            if not item:
                raise ValidationError(f"Row {line} — unknown item code.")
            previous = item.price
            item.price = checked(PriceForm(data), line).cleaned_data["price"]
            item.save(update_fields=["price"])
            AuditEvent.objects.create(actor_id=actor, action="menu.price", subject_id=item.pk,
                                      detail=f"INR {previous:.2f} → {item.price:.2f}")
        else:
            name = data["category"]
            group = Category.objects.filter(name__iexact=name).first()
            if group is None:
                group = checked(CategoryForm({"name": name, "position": 0}), line).save()
            data.update(category=group.pk, available=True)
            checked(ItemForm(data), line).save()
    if not seen:
        raise ValidationError("Include at least one data row.")
    return len(seen)
