from uuid import uuid4

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.api.models import AccessToken
from apps.billing.models import Bill
from apps.menu.models import MenuItem
from apps.menu.sample_v1 import load_samples
from apps.subscriptions.models import Subscription
from apps.tenants.context import tenant_scope
from apps.tenants.models import CafeSettings, Membership, Shift, Tenant

pytestmark = pytest.mark.django_db
ACCESS = "/t/beans/api-access/"
ROOT = "/api/v1/beans/"
MENU = ROOT + "menu/"
BILLS = ROOT + "bills/"
REPORT = ROOT + "reports/"


def issue(client):
    result = client.post(ACCESS, {"action": "issue"})
    assert result.status_code == 200
    return Client(HTTP_AUTHORIZATION="Bearer " + result.context["raw"])


@pytest.fixture
def account(client):
    with tenant_scope(Tenant.objects.create(name="Beans", slug="beans")) as cafe:
        user = User.objects.create_user("owner")
        Membership.objects.create(user=user, role="owner")
        CafeSettings.objects.create(business_name="Beans", phone="9999999999")
        load_samples(cafe)
        client.force_login(user)
        yield user


def test_rotation_and_expiry(account, client):
    assert client.get(MENU).status_code == 401
    assert client.get(ACCESS).status_code == 200
    assert client.post(ACCESS).status_code == 400
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(account)
    assert browser.post(ACCESS, {"action": "issue"}).status_code == 403
    old = issue(client)
    raw = old.defaults["HTTP_AUTHORIZATION"].split()[1]
    assert raw != AccessToken.objects.get().digest
    assert raw.encode() not in client.get(ACCESS).content
    api = issue(client)
    assert old.get(MENU).status_code == 401
    assert api.get(MENU).status_code == 200
    AccessToken.objects.update(expires=timezone.now())
    assert api.get(MENU).status_code == 401
    api = issue(client)
    assert client.post(ACCESS, {"action": "revoke"}).status_code == 302
    assert api.get(MENU).status_code == 401


def test_isolation_even_with_shared_user(account, client):
    api = issue(client)
    with tenant_scope(Tenant.objects.create(name="Other", slug="other")) as other:
        Membership.objects.create(user=account, role="owner")
        load_samples(other)
        item = MenuItem.objects.first()
        for path in ["menu/", "bills/", "reports/"]:
            assert api.get("/api/v1/other/" + path).status_code == 401
    assert api.get(f"{MENU}{item.pk}/").status_code == 404
    Membership.objects.update(role="manager")
    assert api.get(MENU).status_code == 401
    api = issue(client)
    assert api.get(REPORT).status_code == 200
    Membership.objects.update(is_active=False)
    assert api.get(MENU).status_code == 401


def post(api, url, **data):
    return api.post(url, data, content_type="application/json")


def order(api):
    result = api.get(MENU, {"q": "Espresso", "category": "Coffee", "available": "true"})
    assert result.json()["count"] == 1
    item = result.json()["results"][0]
    assert api.get(f"{MENU}{item['id']}/").json()["options"]
    return dict(checkout_id=str(uuid4()), mode="dine", lines=[dict(id=item["id"], qty=2)])


def pay(api):
    review = post(api, BILLS+"review/", **order(api), discount="5")
    assert review.json()["total"] == "175.00"
    data = dict(token=review.json()["token"], payments=[dict(mode="cash", amount="200")])
    response = post(api, BILLS, **data)
    assert response.status_code == 200, response.content
    assert post(api, BILLS, **data).json() == response.json()
    assert response.json()["payments"][0]["change"] == "25.00"
    return response.json()["id"]


def test_checkout_and_reports(account, client):
    api = issue(client)
    pk = pay(api)
    assert Bill.objects.count() == 1
    assert api.get(f"{BILLS}{pk}/").json()["snapshot"]["cashier"] == "owner"
    assert api.get(BILLS, {"payment": "cash", "status": "paid"}).json()["count"] == 1
    assert api.get(BILLS, {"payment": "upi"}).json()["count"] == 0
    sales = api.get(REPORT, {"interval": "month"}).json()
    assert sales["totals"]["Net sales"] == "175.00"
    assert sales["breakdowns"]["Payment modes"][0]["Mode"] == "CASH"
    assert api.get(REPORT, {"interval": "year"}).status_code == 400
    assert api.get(BILLS, {"status": "illegal"}).status_code == 400


def test_cashier_scope(account, client):
    pk = pay(issue(client))
    cashier = User.objects.create_user("cashier")
    Membership.objects.create(user=cashier)
    client.force_login(cashier)
    api = issue(client)
    assert api.get(REPORT).status_code == 403
    assert api.get(f"{BILLS}{pk}/").status_code == 404
    shift = Shift.objects.create(user=cashier)
    pay(api)
    assert api.get(BILLS).json()["count"] == 1
    shift.closed = timezone.now()
    shift.save()
    assert api.get(BILLS).json()["count"] == 0
    MenuItem.objects.update(available=False)
    assert api.get(MENU).json()["count"] == 0


def test_validation_and_expired_plan(account, client):
    api = issue(client)
    data = order(api)
    assert api.get(MENU, {"available": "bad"}).status_code == 400
    assert post(api, BILLS+"review/", **data, discount="100").status_code == 403
    assert post(api, BILLS+"review/", **dict(data, mode="table")).status_code == 400
    assert post(api, BILLS, token="bad", payments=[dict(mode="cash", amount="1")]).status_code == 400
    assert post(api, BILLS).status_code == 400
    Subscription.objects.update(ends_at=timezone.now())
    assert post(api, BILLS+"review/", **data).status_code == 403
    assert api.get(MENU).status_code == 200
    assert client.post(ACCESS, {"action": "issue"}).status_code == 403
    assert client.post(ACCESS, {"action": "revoke"}).status_code == 302
    assert api.get(MENU).status_code == 401


def test_public_docs(client):
    assert client.get("/api/docs/").status_code == 200
    schema = client.get("/api/schema/?format=json").json()
    assert schema["components"]["securitySchemes"]["CafeToken"]["scheme"] == "bearer"
    assert len(schema["paths"]) == 6


def test_missing_cafe_and_invalid_id(account, client):
    api = issue(client)
    response = api.get("/api/v1/unknown/menu/")
    assert response.status_code == 404 and "detail" in response.json()
    assert api.get(f"{MENU}{2**64}/").status_code == 404
    assert "no-store" in api.get(MENU)["Cache-Control"]


def test_pin_session_cannot_issue_token(account, client):
    member = Membership.objects.get()
    session = client.session
    session["pin_member"] = member.pk
    session["pin_stamp"] = member.pin_stamp()
    session.save()
    assert client.post(ACCESS, {"action": "issue"}).status_code == 403
    assert not AccessToken.objects.exists()
