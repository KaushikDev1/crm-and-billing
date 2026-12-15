from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import connection, connections
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Bill, OfflineSale, Payment
from apps.billing.offline import breakdown
from apps.billing.services.cart import calculate_cart
from apps.menu.models import MenuItem
from apps.menu.sample_v1 import load_samples
from apps.subscriptions.models import Subscription
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, CafeSettings, Membership, Shift, Tenant

pytestmark = pytest.mark.django_db
POS = "/t/beans/pos/"


@pytest.fixture
def sale(client):
    with tenant_scope(Tenant.objects.create(name="Beans", slug="beans")) as cafe:
        cashier = User.objects.create_user("counter")
        Membership.objects.create(user=cashier)
        client.force_login(cashier)
        CafeSettings.objects.create(business_name="Beans", phone="1234567890",
                                    gst_enabled=True, gstin="27AAPFU0939F1ZV", inclusive=True, service_charge="3.50")
        load_samples(cafe)
        cart = dict(mode="takeaway", lines=[dict(id=MenuItem.objects.get(code="S11").pk, qty=2)])
        device = client.get(POS).context["device"]
        yield dict(id=str(uuid4()), created=timezone.now().isoformat(), ticket=device["ticket"],
                   cart=cart, quote=breakdown(calculate_cart(cart)[1]), cash="200")


def sync(client, payload, root=POS):
    return client.post(root+"sync/", payload, content_type="application/json")


def test_retry_after_menu_change(client, sale):
    result = sync(client, sale)
    assert result.status_code == 200, result.content
    MenuItem.objects.update(price=800)
    assert sync(client, sale).json() == result.json()
    assert sync(client, dict(sale, cash="500")).status_code == 409
    assert OfflineSale.objects.get().bill == Bill.objects.get()
    assert Payment.objects.count() == AuditEvent.objects.filter(action="offline.sync").count() == 1


def test_tenant_user_and_csrf(client, sale):
    cashier = User.objects.get()
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(cashier)
    assert sync(browser, sale).status_code == 403
    with tenant_scope(Tenant.objects.create(name="Two", slug="two")):
        Membership.objects.create(user=cashier)
        assert sync(client, sale, "/t/two/pos/").status_code == 409
    other = User.objects.create_user("second")
    Membership.objects.create(user=other)
    client.force_login(other)
    assert sync(client, sale).status_code == 409
    client.logout()
    assert sync(client, sale).status_code == 404
    assert not Bill.objects.exists()


def test_conflicts_and_rollback(client, sale):
    for bad in [dict(quote={}), dict(created=(timezone.now()+timedelta(days=1)).isoformat()),
                dict(cash="1"), dict(cart=dict(sale["cart"], mode="table", table="T1")),
                dict(cart=dict(sale["cart"], discount="50"))]:
        assert sync(client, dict(sale, **bad)).status_code == 409
    assert sync(client, dict(sale, ticket="invalid")).status_code == 400
    assert sync(client, {}).status_code == 400
    MenuItem.objects.update(price=100)
    assert sync(client, sale).status_code == 409
    Shift.objects.create(user=User.objects.get())
    assert b"Shift changed" in sync(client, sale).content
    Subscription.objects.update(ends_at=timezone.now())
    assert sync(client, sale).status_code == 403
    assert not Bill.objects.exists() and not Payment.objects.exists()


def test_shell_is_public_and_empty(client, sale):
    response = client.get(POS+"shell/")
    assert b"locked-shell" in response.content
    for value in [sale["ticket"], "Espresso", "csrfmiddlewaretoken\" value=", "counter"]:
        assert value.encode() not in response.content
    assert not response.cookies
    assert client.get(POS+"session/").json()["member"] == Membership.objects.get().pk
    manifest = client.get(POS+"manifest.webmanifest")
    import json
    assert json.loads(manifest.content)["display"] == "standalone"
    assert b"navigate" in client.get(POS+"sw.js").content


@pytest.mark.django_db(transaction=True)
def test_parallel_offline_sync(client, sale):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locking")
    barrier = Barrier(2)

    def worker(_):
        try:
            browser = Client()
            browser.cookies.update(client.cookies)
            barrier.wait(timeout=10)
            response = sync(browser, sale)
            assert response.status_code == 200
            return response.json()["number"]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert len(set(pool.map(worker, range(2)))) == 1
    assert Bill.objects.count() == Payment.objects.count() == OfflineSale.objects.count() == 1
