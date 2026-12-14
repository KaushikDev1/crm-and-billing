import json

import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from apps.accounts.models import User
from apps.billing.models import HeldOrder
from apps.menu.models import MenuItem
from apps.menu.sample_v1 import load_samples
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, CafeSettings, Membership, Tenant

pytestmark = pytest.mark.django_db
URL = "/t/mint/pos/"


@pytest.fixture
def cart(client, settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    settings.POS_DISCOUNT_LIMIT = 10
    cafe = Tenant.objects.create(name="Mint", slug="mint")
    with tenant_scope(cafe):
        for role in Membership.Role.values:
            user = User.objects.create_user(role)
            Membership.objects.create(user=user, role=role, pin_hash=make_password("014789"))
        client.force_login(User.objects.get(username="cashier"))
        CafeSettings.objects.create(business_name="Mint", phone="1234567890",
                                    gst_enabled=True, gstin="27AAPFU0939F1ZV", inclusive=False)
        load_samples(cafe)
        item = MenuItem.objects.get(code="S11")
        yield dict(mode="table", table="T4", name="Raj", phone="919876543210",
                   lines=[dict(id=item.pk, qty=2, note="Less sugar", price=0,
                               variant=item.options.get(name="Large").pk,
                               addons=[item.options.get(kind="addon").pk])])


def send(client, cart, action="quote", **params):
    return client.post(URL, {"action": action, "cart": json.dumps(cart), **params})


def test_screen(client, cart):
    assert b"Open POS" in client.get("/t/mint/").content
    assert b"Espresso" in client.get(URL).content
    assert Client(enforce_csrf_checks=True).post(URL, {}).status_code == 403
    client.logout()
    assert client.get(URL).status_code == 404


def test_live_quote(client, cart):
    response = send(client, cart).json()
    assert response["subtotal"] == "340.00"
    assert response["total"] == "357.00"
    assert response["tax"]["cgst"] == "8.50"
    cart.update(mode="takeaway", interstate=True, discount="10", kind="percent")
    result = send(client, cart, "review").json()
    assert result["tax"]["igst"] == "15.30"
    assert not result["approval"]
    assert not HeldOrder.objects.exists()


@pytest.mark.parametrize("invalid", [
    {"mode": "invalid"}, {"table": ""}, {"phone": "abc"}, {"lines": []},
    {"lines": [{}]}, {"lines": [None]}, {"discount": "-1"}, {"discount": "1e2"},
    {"discount": "101", "kind": "percent"}, {"interstate": 1}, {"name": "x"*101},
])
def test_invalid_cart(client, cart, invalid):
    assert send(client, {**cart, **invalid}, "hold").status_code == 400
    assert not HeldOrder.objects.exists()


def test_multiple_holds_and_revision(client, cart):
    pk = send(client, cart, "hold").json()["hold_id"]
    send(client, dict(cart, mode="dine"), "hold")
    assert HeldOrder.objects.count() == 2
    ref = dict(hold_id=pk, revision=1)
    saved = send(client, {}, "resume", **ref).json()["cart"]
    assert saved["lines"][0]["note"] == "Less sugar"
    assert saved["phone"] == cart["phone"] and saved["table"] == "T4"
    assert "price" not in saved["lines"][0]
    saved["lines"][0]["qty"] = 1
    assert send(client, saved, "hold", **ref).json()["total"] == "179.00"
    for action in ("hold", "discard", "resume", "review"):
        assert send(client, cart, action, **ref).status_code == 409
    assert send(client, {}, "discard", hold_id=pk, revision=2).status_code == 200
    assert HeldOrder.objects.count() == 1


def test_discount_approval(client, cart):
    cart["lines"][0].update(discount="10", kind="percent")
    cart.update(discount="1", kind="fixed")
    assert send(client, cart).json()["approval"]
    for name, pin in [("cashier", "014789"), ("owner", "123456")]:
        assert send(client, cart, "hold", manager=name, pin=pin).status_code == 403
    assert not HeldOrder.objects.exists()
    assert send(client, cart, "hold", manager="manager", pin="014789").status_code == 200
    assert "014789" not in json.dumps(HeldOrder.objects.get().cart)
    assert AuditEvent.objects.get().subject_id == User.objects.get(username="manager").pk
    assert send(client, cart, "review").status_code == 403


def test_approval_limit(client, cart):
    cart.update(discount="100")
    for _ in range(5):
        assert send(client, cart, "review", manager="owner", pin="111111").status_code == 403
    assert send(client, cart, "review", manager="owner", pin="014789").status_code == 403


def test_access_boundaries(client, cart):
    pk = send(client, cart, "hold").json()["hold_id"]
    client.force_login(User.objects.get(username="manager"))
    assert send(client, {}, "resume", hold_id=pk, revision=1).status_code == 404
    other = Tenant.objects.create(name="Other", slug="other")
    with tenant_scope(other):
        foreign = User.objects.create_user("foreign")
        Membership.objects.create(user=foreign, role="owner", pin_hash=make_password("014789"))
        load_samples(other)
        other_item = MenuItem.objects.first()
    assert send(client, dict(cart, discount="60"), "hold",
                manager="foreign", pin="014789").status_code == 403
    assert client.get(URL+f"photo/{other_item.pk}/").status_code == 404
    assert send(client, dict(cart, lines=[dict(id=other_item.pk, qty=1)])).status_code == 400
    MenuItem.objects.update(available=False)
    assert send(client, cart, "review").status_code == 400
