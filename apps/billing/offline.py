import json
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from apps.tenants.models import AuditEvent, CafeSettings, Membership, Shift, Tenant
from .models import Bill, OfflineSale
from .services.cart import approval_needed, calculate_cart
from .services.checkout import authorize_review, checkout, digest

SALT = "pos.offline.v1"


def shift_id(request):
    return Shift.objects.filter(user=request.user, closed=None).values_list("pk", flat=True).first()


def device_settings(request):
    profile = CafeSettings.objects.defer("logo_png").first()
    if not profile or request.subscription.status == "expired":
        return None
    now = timezone.now()
    end = min(now + timedelta(hours=8), request.subscription.ends_at)
    scope = dict(cafe=request.tenant.pk, member=request.member.pk, shift=shift_id(request),
                 start=int(now.timestamp()), end=int(end.timestamp()))
    return dict(user=request.user.username, member=request.member.pk, cafe=request.tenant.pk,
                gst=profile.gst_enabled, inclusive=profile.inclusive, service=str(profile.service_charge),
                limit=settings.POS_DISCOUNT_LIMIT, until=scope["end"], ticket=signing.dumps(scope, salt=SALT))


@never_cache
@require_safe
def session(request):
    return JsonResponse({"csrf": get_token(request), "member": request.member.pk})


def breakdown(quote):
    return dict(total=str(quote.grand_total), subtotal=str(quote.subtotal), discount=str(quote.discount),
                rounding=str(quote.round_off), gst=str(quote.tax.total_tax),
                lines=[str(row.tax.total) for row in quote.lines],
                tax={name: str(value) for name, value in vars(quote.tax).items()})


@transaction.atomic
def reconcile(request, data):
    # Lock order matches checkout. Replays must still succeed after a menu change.
    Tenant.objects.select_for_update().get(pk=request.tenant.pk)
    member = Membership.objects.select_for_update().get(pk=request.member.pk)
    if not member.is_active or member.role != request.member.role:
        raise ValueError("Membership changed. Sign in again.")
    scope = signing.loads(data["ticket"], salt=SALT)
    if (scope["cafe"], scope["member"]) != (request.tenant.pk, member.pk):
        raise ValueError("Sign in with the original cafe account.")
    key = UUID(data["id"])
    fingerprint = digest(data)
    existing = Bill.objects.filter(checkout_id=key).first()
    if existing:
        if existing.cashier_id == request.user.pk and OfflineSale.objects.filter(
            bill=existing, payload_hash=fingerprint
        ).exists():
            return existing
        raise ValueError("Checkout ID already used. Check bill history.")
    recorded = parse_datetime(data["created"])
    if not recorded or timezone.is_naive(recorded) or not (
        scope["start"] - 60 <= recorded.timestamp() < scope["end"]
    ):
        raise ValueError("Invalid offline sale time. Reconcile manually.")
    if scope["shift"] != shift_id(request):
        raise ValueError("Shift changed. Reconcile with the original cashier.")
    cart, quote = calculate_cart(data["cart"])
    if cart["mode"] == "table" or approval_needed(quote):
        raise ValueError("Table or manager approval requires online POS.")
    if data["quote"] != breakdown(quote):
        raise ValueError("Pricing changed. Compare the saved amount with the current menu.")
    token = authorize_review(request, cart, quote, None, None, checkout_id=key)
    bill = checkout(request, token, [{"mode": "cash", "amount": data["cash"]}])
    OfflineSale.objects.create(bill=bill, payload_hash=fingerprint, device_time=recorded)
    AuditEvent.objects.create(actor_id=request.user.pk, action="offline.sync", subject_id=bill.pk,
                              detail=f"{bill.number} · {key}")
    return bill


@never_cache
@require_POST
def sync(request):
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict) or not all(isinstance(data.get(k), str)
                                                 for k in ("id", "ticket", "created", "cash")):
            return JsonResponse({"error": "Invalid queued sale."}, status=400)
        bill = reconcile(request, data)
    except (json.JSONDecodeError, KeyError, TypeError, RecursionError, signing.BadSignature, OverflowError, UnicodeError):
        return JsonResponse({"error": "Invalid queued sale or device ticket."}, status=400)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    except IntegrityError:
        return JsonResponse({"error": "Checkout conflict. Retry with the original ID."}, status=409)
    return JsonResponse({"number": bill.number, "url": reverse("invoice", args=[request.tenant.slug, bill.pk])})
