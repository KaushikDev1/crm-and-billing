import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import connection, connections
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import Bill, DiningTable, HeldOrder
from apps.menu.models import MenuItem
from apps.menu.sample_v1 import load_samples
from apps.subscriptions.models import Subscription
from apps.tenants.context import tenant_scope
from apps.tenants.models import CafeSettings, Membership, Tenant

pytestmark = pytest.mark.django_db
BOARD = "/t/tea/tables/"
POS = "/t/tea/pos/"
TABLE = dict(code="t1", floor="Patio", seats=4)


@pytest.fixture
def cart(client):
    with tenant_scope(Tenant.objects.create(name="Tea", slug="tea")) as cafe:
        for role in Membership.Role.values:
            user = User.objects.create_user(role)
            Membership.objects.create(user=user, role=role)
        client.force_login(User.objects.get(username="owner"))
        CafeSettings.objects.create(business_name="Tea", phone="1234567890")
        load_samples(cafe)
        yield dict(mode="table", table="T1", lines=[dict(id=MenuItem.objects.get(code="S21").pk, qty=1)])


def send(client, cart, action="hold", **ref):
    return client.post(POS, dict(action=action, cart=json.dumps(cart), **ref))


def pay(client, token, amount="100"):
    payments = json.dumps([dict(mode="cash", amount=amount)])
    return client.post(POS+"pay/", dict(token=token, payments=payments))


def add(client):
    assert client.post(BOARD+"new/", TABLE).status_code == 302
    return DiningTable.objects.get(code="T1")


def test_configure(client, cart):
    assert b"No tables configured" in client.get(BOARD).content
    assert client.post(BOARD+"new/", dict(TABLE, seats=0)).context["form"].errors
    table = add(client)
    assert client.post(BOARD+"new/", dict(TABLE, code="T1")).context["form"].errors
    url = f"{BOARD}{table.pk}/"
    assert client.post(url, dict(TABLE, floor="Roof", revision=1)).status_code == 302
    assert b"Roof" in client.get(BOARD).content
    client.post(url, dict(action="remove", revision=1))
    assert DiningTable.objects.exists()
    client.post(url, dict(action="remove", revision=2))
    assert not DiningTable.objects.exists()


def test_manual_transition(client, cart):
    send(client, cart)
    assert client.post(BOARD+"new/", TABLE).context["form"].errors
    assert not DiningTable.objects.exists()


def test_permissions_and_isolation(client, cart):
    add(client)
    with tenant_scope(Tenant.objects.create(name="Other", slug="other")):
        other = DiningTable.objects.create(code="X", floor="Private", seats=2)
    assert client.get(f"{BOARD}{other.pk}/").status_code == 404
    assert b"Private" not in client.get(BOARD).content
    assert send(client, dict(cart, table="X")).status_code == 409
    assert client.get("/t/other/tables/").status_code == 404
    client.force_login(User.objects.get(username="cashier"))
    assert client.get(BOARD).status_code == 200
    assert client.post(BOARD+"new/", TABLE).status_code == 403
    client.force_login(User.objects.get(username="manager"))
    Subscription.objects.update(ends_at=timezone.now())
    assert client.post(BOARD+"new/", TABLE).status_code == 403
    assert b"Read only" in client.get(BOARD).content


def test_hold_transfer_checkout(client, cart):
    table = add(client)
    add_url = BOARD+"new/"
    client.post(add_url, dict(TABLE, code="T2"))
    pk = send(client, cart).json()["hold_id"]
    assert b"1 occupied" in client.get(BOARD).content
    ref = dict(hold_id=pk, revision=1)
    assert send(client, cart).status_code == 409
    assert send(client, dict(cart, table="T2"), **ref).status_code == 200
    assert not HeldOrder.objects.filter(table=table).exists()
    moved = send(client, cart, "resume", hold_id=pk, revision=2).json()["cart"]
    assert moved["table"] == "T2"
    token = send(client, moved, "review", hold_id=pk, revision=2).json()["token"]
    assert pay(client, token, "1").status_code == 400
    assert HeldOrder.objects.exists()
    assert pay(client, token).status_code == pay(client, token).status_code == 200
    assert not HeldOrder.objects.exists()
    assert Bill.objects.get().snapshot["table"] == "T2"


def test_manager_takeover(client, cart):
    table = add(client)
    url = f"{BOARD}{table.pk}/"
    client.force_login(User.objects.get(username="cashier"))
    pk = send(client, cart).json()["hold_id"]
    token = send(client, cart, "review", hold_id=pk, revision=1).json()["token"]
    table.refresh_from_db()
    client.force_login(User.objects.get(username="manager"))
    client.post(url, dict(action="remove", revision=table.revision))
    assert DiningTable.objects.exists()
    assert client.post(url, dict(action="takeover", revision=table.revision)).url == POS+f"?resume={pk}"
    client.force_login(User.objects.get(username="cashier"))
    assert pay(client, token).status_code == 400
    assert send(client, cart, "resume", hold_id=pk, revision=2).status_code == 404
    client.force_login(User.objects.get(username="manager"))
    assert send(client, cart, "discard", hold_id=pk, revision=2).status_code == 200
    assert b"1 available" in client.get(BOARD).content


def test_competing_reviews(client, cart):
    add(client)
    first, second = [send(client, cart, "review").json()["token"] for _ in range(2)]
    assert pay(client, first).status_code == 200
    assert pay(client, second).status_code == 400
    assert Bill.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_hold(client, cart):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locking")
    add(client)
    barrier = Barrier(2)
    clients = [Client(), Client()]
    for browser, role in zip(clients, ["owner", "cashier"]):
        browser.force_login(User.objects.get(username=role))

    def worker(browser):
        try:
            barrier.wait(timeout=10)
            return send(browser, cart).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(worker, clients)) == [200, 409]
    assert HeldOrder.objects.count() == 1


def test_api_uses_same_occupancy_checks(client, cart):
    from uuid import uuid4

    add(client)
    raw = client.post("/t/tea/api-access/", {"action": "issue"}).context["raw"]
    api = Client(HTTP_AUTHORIZATION="Bearer " + raw)
    url = "/api/v1/tea/bills/"
    data = dict(cart, checkout_id=str(uuid4()))
    response = api.post(url+"review/", data, content_type="application/json")
    assert response.status_code == 200
    send(client, cart)
    assert api.post(url+"review/", data, content_type="application/json").status_code == 400
    payment = dict(token=response.json()["token"], payments=[{"mode": "cash", "amount": "100"}])
    assert api.post(url, payment, content_type="application/json").status_code == 400
    assert not Bill.objects.exists() and HeldOrder.objects.count() == 1
