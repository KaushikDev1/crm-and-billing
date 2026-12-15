from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import Plan, SubscriptionPayment
from .services import bill_count, offer, purchase, staff_count


@never_cache
@require_http_methods(["GET", "POST"])
def subscription(request):
    if request.member.role != "owner":
        raise PermissionDenied
    error = None
    if request.method == "POST":
        try:
            purchase(request.user, request.POST.get("offer", ""), request.POST.get("outcome"))
        except (signing.BadSignature, Plan.DoesNotExist):
            error = "Invalid or expired offer. Please review the plans again."
        except ValueError as exc:
            error = str(exc)
        else:
            return redirect("subscription", request.tenant.slug)
    return render(request, "subscriptions/account.html", {
        "sub": request.subscription, "staff": staff_count(), "bills": bill_count(timezone.now()),
        "plans": [(p, offer(request.subscription, p, request.user))
                  for p in Plan.objects.order_by("price_inr")],
        "payments": SubscriptionPayment.objects.order_by("-created")[:10],
        "mock": settings.RAZORPAY_MOCK, "error": error,
    }, status=400 if error else 200)
