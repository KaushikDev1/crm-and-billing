from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.billing.models import Bill
from apps.tenants.context import tenant_id
from apps.tenants.models import AuditEvent, Membership, Tenant
from .models import Plan, Subscription, SubscriptionPayment


def staff_count():
    return Membership.objects.filter(is_active=True).exclude(role="owner").count()


def bill_count(now):
    start = timezone.localtime(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    return Bill.objects.filter(issued__gte=start, issued__lt=end).count()


def check_capacity(resource, now=None):
    # Same lock order as checkout and renewal, held through the caller's insert.
    Tenant.objects.select_for_update().get(pk=tenant_id())
    subscription = Subscription.objects.select_related("plan").get()
    if subscription.status == "expired":
        raise PermissionDenied("Subscription expired")
    if resource == "staff":
        if staff_count() >= subscription.plan.max_staff:
            raise ValueError("Staff limit reached. Disable a staff account or upgrade.")
    elif bill_count(now) >= subscription.plan.max_bills:
        raise ValueError("Monthly bill limit reached. Ask the owner to upgrade.")


def offer(subscription, plan, user):
    return signing.dumps([tenant_id(), user.pk, subscription.revision, plan.pk,
                          plan.price_inr, plan.max_staff, plan.max_bills], salt="subscription")


def razorpay_mock(outcome):
    if not settings.RAZORPAY_MOCK:
        raise PermissionDenied
    if outcome != "success":
        raise ValueError("Mock payment failed. Your subscription is unchanged.")
    return "mock_" + uuid4().hex


@transaction.atomic
def purchase(user, token, outcome):
    Tenant.objects.select_for_update().get(pk=tenant_id())
    if not Membership.objects.select_for_update().filter(user=user, role="owner", is_active=True).exists():
        raise PermissionDenied
    sub = Subscription.objects.get()
    data = signing.loads(token, salt="subscription", max_age=900)
    plan = Plan.objects.select_for_update().get(pk=data[3])
    if data != [tenant_id(), user.pk, sub.revision, plan.pk, plan.price_inr,
                plan.max_staff, plan.max_bills]:
        raise ValueError("Offer changed or already used. Review the current plan.")
    now = timezone.now()
    if sub.status == "active" and sub.plan_id != plan.pk:
        if plan.max_staff < sub.plan.max_staff or plan.max_bills < sub.plan.max_bills:
            raise ValueError("Choose a lower plan after your paid term expires.")
    if staff_count() > plan.max_staff or bill_count(now) > plan.max_bills:
        raise ValueError("Current usage exceeds this plan. Choose a larger plan.")
    reference = razorpay_mock(outcome)
    base = max(sub.ends_at, now)
    if sub.status == "active" and sub.plan_id != plan.pk and plan.price_inr:
        # Carry remaining value into the new tier using the listed rate ratio.
        base = now + (base - now) * sub.plan.price_inr / plan.price_inr
    sub.ends_at = base + timedelta(days=30)
    sub.plan = plan
    sub.revision += 1
    sub.save()
    SubscriptionPayment.objects.create(reference=reference, plan=plan,
                                       amount_inr=plan.price_inr, ends_at=sub.ends_at)
    AuditEvent.objects.create(action="subscription.mock", actor_id=user.pk)
