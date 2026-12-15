import csv
from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.deletion import ProtectedError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from apps.tenants.models import AuditEvent, CafeSettings, Membership
from .forms import CategoryForm, ItemForm, OptionForm, UploadForm
from .imports import COLUMNS, PRICE_COLUMNS, import_csv
from .models import Category, ItemOption, MenuItem


def manage(view):
    @never_cache
    @wraps(view)
    def guarded(request, *args, **kwargs):
        if request.member.role not in (Membership.Role.OWNER, Membership.Role.MANAGER):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return guarded


def active_items():
    return MenuItem.objects.filter(archived=False)


@manage
@require_safe
def index(request):
    items = (active_items().select_related("category").prefetch_related("options")
             .defer("image_png").annotate(photo_size=Length("image_png")))
    term = request.GET.get("q", "").strip()[:120]
    group = request.GET.get("category", "")
    status = request.GET.get("status")
    if term:
        items = items.filter(Q(name__icontains=term) | Q(code__icontains=term))
    if group:
        if not group.isascii() or not group.isdigit() or len(group) > 18:
            raise Http404
        items = items.filter(category_id=group)
    if status in ("yes", "no"):
        items = items.filter(available=status == "yes")
    return render(request, "menu/index.html", {
        "items": items, "categories": Category.objects.all(), "term": term,
        "group": group, "status": status,
    })


@manage
@require_safe
def photo(request, pk):
    item = get_object_or_404(active_items(), pk=pk)
    if not item.image_png:
        raise Http404
    return HttpResponse(bytes(item.image_png), content_type="image/png")


@manage
@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit(request, kind, pk=None, item_id=None):
    slug = request.tenant.slug
    parent = None
    initial = {}
    if kind == "category":
        form_type, records = CategoryForm, Category.objects.all()
        obj = Category()
    elif kind == "item":
        form_type, records = ItemForm, active_items()
        obj = MenuItem()
        if not pk:
            profile = CafeSettings.objects.only("gst_rate").first()
            initial["gst_rate"] = profile.gst_rate if profile else 5
    else:
        parent = get_object_or_404(active_items(), pk=item_id)
        form_type, records = OptionForm, ItemOption.objects.filter(item=parent)
        obj = ItemOption(item=parent)
    if pk is not None:
        obj = get_object_or_404(records.select_for_update(), pk=pk)
    action = request.POST.get("action", "save")
    if action == "delete" and pk:
        try:
            with transaction.atomic():
                obj.delete()
        except ProtectedError:
            messages.error(request, "Category is used by active or archived items.")
        return redirect("menu", slug)
    if action == "toggle" and kind == "item" and pk:
        obj.available = not obj.available
        obj.save(update_fields=["available"])
        return redirect("menu", slug)
    if action != "save":
        raise Http404
    previous = getattr(obj, "price", None)
    form = form_type(request.POST if request.method == "POST" else None,
                     request.FILES or None, instance=obj, initial=initial)
    if form.is_valid():
        try:
            with transaction.atomic():
                form.save()
                if pk and "price" in form.changed_data:
                    AuditEvent.objects.create(actor_id=request.user.pk, action=f"{kind}.price",
                                              subject_id=obj.pk, detail=f"INR {previous:.2f} → {obj.price:.2f}")
        except IntegrityError:
            form.add_error(None, "Conflict with another menu change. Refresh and retry.")
        else:
            return redirect("menu", slug)
    return render(request, "menu/edit.html", {
        "form": form, "kind": kind, "editing": pk, "parent": parent,
    })


@manage
@require_safe
def sample(request, prices=False):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="prices.csv"' if prices else (
        'attachment; filename="menu.csv"'
    )
    writer = csv.writer(response)
    if prices:
        writer.writerow(PRICE_COLUMNS)
        for code, price in active_items().values_list("code", "price"):
            writer.writerow([code, price])
    else:
        writer.writerow(COLUMNS)
        writer.writerow(["Coffee", "MOCHA", "Mocha", "160.00", 5, "veg", "", "Chocolate coffee"])
    return response


@manage
@require_http_methods(["GET", "POST"])
def upload(request, prices=False):
    form = UploadForm(request.POST if request.method == "POST" else None, request.FILES or None)
    if form.is_valid():
        try:
            count = import_csv(form.cleaned_data["file"], request.user.pk, prices)
        except ValidationError as exc:
            form.add_error("file", exc)
        except (UnicodeError, csv.Error, IntegrityError):
            form.add_error("file", "Check UTF-8 encoding, CSV structure and unique codes.")
        else:
            messages.success(request, f"Saved {count} items.")
            return redirect("menu", request.tenant.slug)
    return render(request, "menu/upload.html", {"form": form, "prices": prices})
