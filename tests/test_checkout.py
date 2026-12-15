import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection, connections
from django.test import Client

from apps.accounts.models import User
from apps.billing.models import Bill, BillSequence, HeldOrder, Payment
from apps.menu.models import MenuItem
from apps.menu.sample_v1 import load_samples
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, CafeSettings, Membership, Tenant

pytestmark = pytest.mark.django_db
POS = "/t/cup/pos/"


@pytest.fixture
def sale(client):
    cafe = Tenant.objects.create(name="Cup", slug="cup")
    with tenant_scope(cafe):
        user = User.objects.create_user("clerk")
        Membership.objects.create(user=user)
        client.force_login(user)
        CafeSettings.objects.create(business_name="Morning Cup", address="Delhi",
                                    phone="1234567890", footer="Visit again")
        load_samples(cafe)
        return dict(mode="dine", name="Alex", phone="9123456789",
                    lines=[dict(id=MenuItem.objects.get(code="S11").pk, qty=2)])


def review(client, cart, **params):
    result = client.post(POS, dict(action="review", cart=json.dumps(cart), **params))
    assert result.status_code == 200, result.content
    return result.json()["token"]


def pay(client, token, payments=None):
    if payments is None:
        payments = [dict(mode="cash", amount="200")]
    return client.post(POS+"pay/", dict(token=token, payments=json.dumps(payments)))


def test_cash_replay_snapshot_and_print(client, sale):
    token = review(client, sale)
    result = pay(client, token)
    assert result.status_code == 200, result.content
    assert pay(client, token).json() == result.json()
    assert pay(client, token, [dict(mode="cash", amount="180")]).status_code == 400
    url = result.json()["url"]
    with tenant_scope(Tenant.objects.get()):
        assert Payment.objects.get().change == 20
        assert Bill.objects.get().total == 180
        assert AuditEvent.objects.filter(action="bill.create").count() == 1
        MenuItem.objects.update(name="Changed", price=1)
        CafeSettings.objects.update(business_name="New name")
        for record in [Bill.objects.get(), Payment.objects.get()]:
            with pytest.raises(PermissionDenied):
                record.save()
            with pytest.raises(PermissionDenied):
                record.delete()
            with pytest.raises(PermissionDenied):
                type(record).objects.all().delete()
        with pytest.raises(PermissionDenied):
            Bill.objects.update(total=0)
    for width in ("58", "80"):
        html = client.get(url, {"width": width}).content.decode()
        assert f"width:{width}mm" in html
        assert "Morning Cup" in html and "Espresso" in html and "Changed" not in html
        assert "Visit again" in html and "Alex" in html and "Change ₹20.00" in html
    pdf = client.get(url, {"format": "pdf"})
    assert pdf["Content-Type"] == "application/pdf"
    assert b"".join(pdf.streaming_content).startswith(b"%PDF-")


def test_split_and_reference_reuse(client, sale):
    parts = [dict(mode="cash", amount="100"), dict(mode="upi", reference="abc", amount="80"),
             dict(mode="card", reference="xyz", amount="50")]
    assert pay(client, review(client, sale), parts).status_code == 200
    assert pay(client, review(client, sale), parts).status_code == 409
    with tenant_scope(Tenant.objects.get()):
        assert Bill.objects.count() == 1
        assert Payment.objects.get(mode="cash").change == 50
        assert sum(p.amount for p in Payment.objects.all()) == 180
        assert BillSequence.objects.get().last == 1


@pytest.mark.parametrize("payments", [
    [], [dict(mode="upi", amount="180")], [dict(mode="card", amount="180", reference="FAIL-1")],
    [dict(mode="cash", amount="179.99")], [dict(mode="cash", amount="-2")],
    [dict(mode="upi", amount="181", reference="x")], [dict(mode="cash", amount="1.234")],
    [dict(mode="cash", amount="90")]*2, [dict(mode="wire", amount="180")],
    [dict(mode="cash", amount=180)], [None],
])
def test_rollback_and_held_retry(client, sale, payments):
    pk = client.post(POS, {"cart":json.dumps(sale), "action":"hold"}).json()["hold_id"]
    token = review(client, sale, hold_id=pk, revision=1)
    assert pay(client, token, payments).status_code == 400
    with tenant_scope(Tenant.objects.get()):
        assert HeldOrder.objects.count() == 1
        assert not Bill.objects.exists() and not BillSequence.objects.exists()
    assert pay(client, token).status_code == 200
    assert pay(client, token).status_code == 200
    with tenant_scope(Tenant.objects.get()):
        assert not HeldOrder.objects.exists()
        assert Bill.objects.get().number.endswith("-0001")


def test_tampering_price_changes_and_access(client, sale):
    token = review(client, sale)
    assert pay(client, token+"x").status_code == 400
    with tenant_scope(Tenant.objects.get()):
        MenuItem.objects.update(price=85)
        user = User.objects.create_user("second")
        Membership.objects.create(user=user)
    assert pay(client, token).status_code == 400
    token = review(client, sale)
    url = pay(client, token).json()["url"]
    client.force_login(user)
    assert pay(client, token).status_code == 400
    assert client.get(url).status_code == 404
    with tenant_scope(Tenant.objects.create(name="Two", slug="two")):
        Membership.objects.create(user=user, role="owner")
    assert client.get(url.replace("/cup/", "/two/")).status_code == 404


@pytest.mark.django_db(transaction=True)
def test_concurrent_checkout(client, sale):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locking")
    same = review(client, sale, checkout_id=str(uuid4()))
    tokens = [same, same, review(client, sale), review(client, sale)]
    barrier = Barrier(len(tokens))

    def worker(token):
        try:
            browser = Client()
            browser.cookies.update(client.cookies)
            barrier.wait(timeout=10)
            response = pay(browser, token)
            assert response.status_code == 200, response.content
            return response.json()["number"]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        numbers = list(pool.map(worker, tokens))
    assert numbers[0] == numbers[1]
    assert sorted(n[-4:] for n in set(numbers)) == ["0001", "0002", "0003"]
    with tenant_scope(Tenant.objects.get()):
        assert Bill.objects.count() == Payment.objects.count() == 3


def test_bill_quota_preserves_checkout_retries(client, sale):
    from apps.subscriptions.models import Plan
    from apps.subscriptions.services import bill_count
    from django.utils import timezone
    from datetime import timedelta

    Plan.objects.filter(pk="Basic").update(max_bills=1)
    token = review(client, sale)
    first = pay(client, token)
    assert first.status_code == 200
    assert pay(client, token).json() == first.json()
    blocked = pay(client, review(client, sale))
    assert blocked.status_code == 400 and "limit" in blocked.json()["error"]
    with tenant_scope(Tenant.objects.get()):
        assert bill_count(timezone.now()) == 1
        assert bill_count(timezone.now() + timedelta(days=32)) == 0
        assert Payment.objects.count() == BillSequence.objects.get().last == 1


@pytest.mark.django_db(transaction=True)
def test_last_bill_slot(client, sale):
    from apps.subscriptions.models import Plan

    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locking")
    Plan.objects.filter(pk="Basic").update(max_bills=1)
    tokens = [review(client, sale), review(client, sale)]
    barrier = Barrier(2)

    def worker(token):
        try:
            browser = Client()
            browser.cookies.update(client.cookies)
            barrier.wait(timeout=10)
            return pay(browser, token).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(worker, tokens)) == [200, 400]
    with tenant_scope(Tenant.objects.get()):
        assert Bill.objects.count() == Payment.objects.count() == 1


def test_production_cash_only(client, sale, settings):
    settings.PRODUCTION = True
    assert b'data-cash-only="yes"' in client.get(POS).content
    token = review(client, sale)
    response = pay(client, token, [dict(mode="upi", reference="mock123", amount="180")])
    assert response.status_code == 400 and "cash" in response.json()["error"]
    with tenant_scope(Tenant.objects.get()):
        assert not Bill.objects.exists() and not Payment.objects.exists()
    assert pay(client, token).status_code == 200
