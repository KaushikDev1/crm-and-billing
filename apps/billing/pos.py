import json
from dataclasses import asdict

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models.functions import Length
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from apps.accounts.models import LoginWindow
from apps.accounts.throttle import reserve, window_key
from apps.menu.models import MenuItem
from apps.tenants.models import AuditEvent, Membership
from .models import DiningTable, HeldOrder
from .offline import device_settings
from .services.tables import advance, assignment, lock_cafe
from .services.checkout import authorize_review
from .services.cart import approval_needed, calculate_cart


def available():
    return MenuItem.objects.filter(available=True, archived=False)


def catalog():
    items = (available().select_related("category").prefetch_related("options")
             .defer("image_png").annotate(photo_size=Length("image_png")))
    return [
        dict(id=item.pk, category=item.category.name, name=item.name, code=item.code,
             price=item.price, gst=item.gst_rate, diet=item.get_diet_display(),
             photo=bool(item.photo_size), description=item.description,
             options=[dict(id=o.pk, name=o.name, price=o.price, kind=o.kind)
                      for o in item.options.all()])
        for item in items
    ]


@never_cache
@require_safe
def pos_photo(request, pk):
    item = get_object_or_404(available(), pk=pk)
    if not item.image_png:
        raise Http404
    return HttpResponse(bytes(item.image_png), content_type="image/png")


def approval(request):
    username = request.POST.get("manager", "").strip()
    pin = request.POST.get("pin", "")
    if not username or not pin:
        return None
    actor_key = f"approval:{request.tenant.pk}:{request.user.pk}"
    identity = "identity:" + username.casefold()
    if not reserve(actor_key, 5):
        return None
    if not reserve(identity, 5):
        return None
    member = Membership.objects.filter(
        role__in=["manager", "owner"], is_active=True, user__is_active=True,
        user__username=username,
    ).first()
    if member and member.pin_hash and check_password(pin, member.pin_hash):
        LoginWindow.objects.filter(key__in=[window_key(actor_key), window_key(identity)]).delete()
        return member.user_id
    return None


def error(message, status=400):
    return JsonResponse({"error": message}, status=status)


@never_cache
@sensitive_post_parameters("pin", "cart")
@require_http_methods(["GET", "POST"])
def pos(request):
    if request.member.role not in Membership.Role.values:
        raise PermissionDenied
    holds = HeldOrder.objects.filter(user=request.user)
    if request.method == "GET":
        occupied = dict(HeldOrder.objects.filter(table__isnull=False).values_list("table_id", "user_id"))
        tables = list(DiningTable.objects.all())
        for table in tables:
            table.taken = table.pk in occupied
            table.blocked = table.taken and occupied[table.pk] != request.user.pk
        return render(request, "billing/pos.html", {
            "slug": request.tenant.slug, "cash_only": settings.PRODUCTION, "tables": tables, "device": device_settings(request),
            "catalog": catalog(), "holds": holds, "limit": settings.POS_DISCOUNT_LIMIT,
        })

    action = request.POST.get("action")
    if action not in ("quote", "hold", "review", "resume", "discard"):
        return error("Unknown action.")
    held = None
    if request.POST.get("hold_id") or action in ("resume", "discard"):
        try:
            pk = int(request.POST.get("hold_id", ""))
            revision = int(request.POST.get("revision", ""))
            if not 0 < pk < 2**63 or not 0 < revision < 2**31:
                raise ValueError
        except ValueError:
            return error("Invalid hold reference.")
        held = get_object_or_404(holds, pk=pk)
        if held.revision != revision:
            return error("Hold changed. Reload before continuing.", 409)
        if action == "resume":
            return JsonResponse({"cart": held.cart})
        if action == "discard":
            deleted, _ = holds.filter(pk=pk, revision=revision).delete()
            if not deleted:
                return error("Hold changed. Reload before continuing.", 409)
            return JsonResponse({"discarded": True})

    try:
        cart, quote = calculate_cart(json.loads(request.POST.get("cart", "")))
    except (ValueError, RecursionError) as exc:
        return error(str(exc))
    needed = approval_needed(quote)
    result = dict(subtotal=quote.subtotal, discount=quote.discount, tax=asdict(quote.tax),
                  gst=quote.tax.total_tax, total=quote.grand_total, rounding=quote.round_off,
                  lines=[row.tax.total for row in quote.lines], approval=needed)
    if action == "quote":
        return JsonResponse(result)
    approver = approval(request) if needed else None
    if needed and not approver:
        return error("Active manager or owner PIN required. Check credentials or retry in 5 minutes.", 403)
    if action == "review":
        try:
            result["token"] = authorize_review(request, cart, quote, held, approver)
        except ValueError as exc:
            return error(str(exc))
    with transaction.atomic():
        if action == "hold":
            lock_cafe()
            try:
                state = assignment(cart, held.pk if held else None)
            except ValueError as exc:
                return error(str(exc), 409)
            table_id = state[0] if state else None
            if held:
                changed = holds.filter(pk=pk, revision=revision).update(
                    table_id=table_id, cart=cart, revision=revision + 1, updated=timezone.now())
                if not changed:
                    return error("Hold changed. Reload before continuing.", 409)
            else:
                held = HeldOrder.objects.create(user=request.user, cart=cart, table_id=table_id)
            advance(state)
            if state:
                AuditEvent.objects.create(action="table.hold", actor_id=request.user.pk,
                                          subject_id=table_id, detail=cart["table"])
            result["hold_id"] = held.pk
        if quote.discount:
            AuditEvent.objects.create(action="discount." + action, detail=f"INR {quote.discount:.2f}", actor_id=request.user.pk,
                                      subject_id=approver)
    return JsonResponse(result)
