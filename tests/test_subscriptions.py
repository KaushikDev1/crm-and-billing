from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.subscriptions.models import Plan, Subscription, SubscriptionPayment
from apps.tenants.context import tenant_scope
from apps.tenants.models import Membership, Tenant

pytestmark = pytest.mark.django_db
ROOT = "/t/cup/"
URL = ROOT + "subscription/"


@pytest.fixture
def owner(client, settings):
    settings.RAZORPAY_MOCK = True
    with tenant_scope(Tenant.objects.create(name="Cup", slug="cup")):
        user = User.objects.create_user("owner")
        Membership.objects.create(user=user, role="owner")
        client.force_login(user)
        yield user


def order(client, name="Basic"):
    offers = client.get(URL).context["plans"]
    return dict(offer=next(token for p, token in offers if p.pk == name), outcome="success")


def test_trial_expiry_and_recovery(owner, client):
    sub = Subscription.objects.get()
    assert sub.status == "trial"
    assert timedelta(days=14, seconds=-10) < sub.ends_at - timezone.now() <= timedelta(days=14)
    Subscription.objects.update(ends_at=timezone.now())
    assert b"Read-only" in client.get(ROOT).content
    for path in ["staff/", "pos/", "pos/pay/", "reports/", "setup/profile/"]:
        assert client.post(ROOT + path).status_code == 403
    assert client.get(ROOT + "reports/").status_code == 200
    assert client.post(URL, order(client, "Pro")).status_code == 302
    sub.refresh_from_db()
    assert sub.status == "active" and sub.plan_id == "Pro"
    assert client.post(ROOT + "staff/").status_code == 200
    assert client.post(URL, order(client)).status_code == 400


def test_renewal_replay_and_amount(owner, client):
    sub = Subscription.objects.get()
    end = sub.ends_at
    for i in [1, 2]:
        data = order(client)
        assert client.post(URL, dict(data, amount=1)).status_code == 302
        assert client.post(URL, data).status_code == 400
        sub.refresh_from_db()
        assert sub.ends_at == end + timedelta(days=30*i)
        assert SubscriptionPayment.objects.filter(amount_inr=499).count() == i
    assert client.post(URL, order(client, "Pro")).status_code == 302
    upgrade = SubscriptionPayment.objects.get(plan_id="Pro")
    assert upgrade.amount_inr == 999
    assert timedelta(days=66) < upgrade.ends_at - timezone.now() < timedelta(days=68)


def test_no_charge_on_invalid_or_disabled(owner, client, settings):
    data = order(client)
    assert client.post(URL, dict(data, outcome="fail")).status_code == 400
    assert client.post(URL, dict(data, offer="fake")).status_code == 400
    Plan.objects.filter(pk="Basic").update(price_inr=749)
    assert client.post(URL, data).status_code == 400
    settings.RAZORPAY_MOCK = False
    assert client.post(URL, order(client)).status_code == 403
    assert Subscription.objects.get().status == "trial"
    assert not SubscriptionPayment.objects.exists()


def test_owner_and_tenant_boundaries(owner, client):
    data = order(client)
    with tenant_scope(Tenant.objects.create(name="Two", slug="two")):
        Membership.objects.create(user=owner, role="owner")
        assert client.post("/t/two/subscription/", data).status_code == 400
        assert not SubscriptionPayment.objects.exists()
    for role in ["manager", "cashier"]:
        Membership.objects.update(role=role)
        assert client.get(URL).status_code == client.post(URL, data).status_code == 403
