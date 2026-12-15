import pytest
from django.contrib.auth.hashers import check_password, make_password
from django.core import mail
from django.test import Client

from apps.accounts.models import User
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, Membership, Shift, Tenant

pytestmark = pytest.mark.django_db
PASSWORD = "sample-Trees!905"
PIN = "012345"
ROOT = "/t/beans/"
STAFF = ROOT + "staff/"


@pytest.fixture(autouse=True)
def fast_hash(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def team():
    cafe = Tenant.objects.create(name="Beans", slug="beans")
    with tenant_scope(cafe):
        result = {}
        for role in Membership.Role.values:
            user = User.objects.create_user(role, role+"@example.org", PASSWORD)
            result[role] = Membership.objects.create(
                user=user, role=role, pin_hash=make_password(PIN)
            )
        yield result


def signin(client, method="pin", credential=PIN, username="cashier", cafe="beans"):
    return client.post("/login/", dict(cafe=cafe, username=username,
                                       method=method, credential=credential))


def test_login_and_logout(client, team):
    assert client.get("/login/").status_code == 200
    assert signin(client, "password", PASSWORD).url == ROOT
    assert client.get(ROOT).status_code == 200
    assert client.get(ROOT+"logout/").status_code == 405
    assert client.post(ROOT+"logout/").url == "/login/"
    assert client.get(ROOT).status_code == 404
    assert list(AuditEvent.objects.order_by("pk").values_list("action", flat=True)) == [
        "login.password", "logout"
    ]


def test_pin_boundary(client, team):
    member = team["cashier"]
    other = Tenant.objects.create(name="Other", slug="other")
    with tenant_scope(other):
        Membership.objects.create(user=member.user, role="owner")
    assert signin(client).url == ROOT
    assert "_auth_user_id" not in client.session
    assert client.get("/t/other/").status_code == 404
    assert client.get(ROOT).status_code == 200
    member.is_active = False
    member.save()
    assert client.get(ROOT).status_code == 404
    assert signin(client).status_code == 200


def test_limit(client, team):
    for _ in range(5):
        assert b"Check the cafe" in signin(client, credential="888888").content
    assert signin(client, "password", PASSWORD).status_code == 429
    assert AuditEvent.objects.filter(action="login.failed").count() == 5
    assert client.get(ROOT).status_code == 404


def test_missing_cafe_and_csrf(team, client):
    assert b"Check the cafe" in signin(client, cafe="unknown").content
    assert signin(Client(enforce_csrf_checks=True)).status_code == 403


@pytest.mark.parametrize("actor,role,allowed", [
    ("owner", "manager", True), ("manager", "cashier", True),
    ("manager", "manager", False), ("owner", "owner", False),
])
def test_add_staff(client, team, actor, role, allowed):
    client.force_login(team[actor].user)
    assert client.get(STAFF).status_code == 200
    data = dict(username="newstaff", role=role, email="new@example.org",
                password1=PASSWORD, password2=PASSWORD, pin=PIN)
    assert client.post(STAFF, dict(data, pin="123")).status_code == 200
    response = client.post(STAFF, data)
    assert User.objects.filter(username="newstaff").exists() == allowed
    if allowed:
        assert response.url == STAFF
        member = Membership.objects.get(user__username="newstaff")
        assert member.role == role and check_password(PIN, member.pin_hash)
        assert member.pin_hash != PIN
        assert AuditEvent.objects.get().subject_id == member.user_id


def test_owner_controls(client, team):
    url = STAFF + str(team["cashier"].pk) + "/"
    client.force_login(team["manager"].user)
    assert client.post(url, {"action": "manager"}).status_code == 403
    assert client.post(ROOT+"shift/open/").status_code == 403
    client.force_login(team["owner"].user)
    for action in ["disable", "enable", "manager"]:
        assert client.post(url, {"action": action}).url == STAFF
    assert Membership.objects.get(pk=team["cashier"].pk).role == "manager"
    assert client.post(url, {"action": "owner"}).status_code == 400
    with tenant_scope(Tenant.objects.create(name="Other", slug="other")):
        foreign = Membership.objects.create(user=team["cashier"].user)
    assert client.post(f"{STAFF}{foreign.pk}/", {"action": "disable"}).status_code == 404


def test_cashier_own_shifts(client, team):
    other = User.objects.create_user("second")
    Membership.objects.create(user=other)
    Shift.objects.create(user=other)
    signin(client)
    assert client.get(STAFF).status_code == client.post(STAFF).status_code == 403
    assert not client.get(ROOT).context["shifts"]
    for action in ("open", "close"):
        url = ROOT + "shift/" + action + "/"
        assert client.post(url, {"user": other.pk}).url == ROOT
        assert client.post(url).status_code == 409
    assert Shift.objects.get(user=other).closed is None
    assert Shift.objects.get(user=team["cashier"].user).closed
    assert client.post(ROOT+"logout/").status_code == 302
    assert client.get(ROOT).status_code == 404


def test_password_reset(client, team):
    tablet = Client()
    signin(tablet)
    assert client.get("/reset/").status_code == 200
    response = client.post("/reset/", {"email": "cashier@example.org"}, follow=True)
    assert b"Check your email" in response.content
    path = mail.outbox[0].body.splitlines()[1].split("testserver")[1]
    confirm = client.get(path).url
    new = "new!BlueMountain792"
    assert client.post(confirm, {"new_password1": new, "new_password2": new}).url == "/login/"
    assert tablet.get(ROOT).status_code == 404
    assert signin(client, "password", PASSWORD).status_code == 200
    assert signin(client, "password", new).url == ROOT


def test_successful_tablet_switches_do_not_lock_user(client, team):
    for _ in range(6):
        assert signin(client).url == ROOT
        assert client.post(ROOT+"logout/").status_code == 302


def test_staff_limit_includes_reactivation(client, team):
    from apps.subscriptions.models import Plan

    Plan.objects.filter(pk="Basic").update(max_staff=1)
    client.force_login(team["owner"].user)
    url = STAFF + str(team["cashier"].pk) + "/"
    assert client.post(url, {"action": "disable"}).status_code == 302
    assert client.post(url, {"action": "enable"}).status_code == 409
    data = dict(username="newstaff", role="cashier", email="new@example.org",
                password1=PASSWORD, password2=PASSWORD, pin=PIN)
    assert b"Staff limit reached" in client.post(STAFF, data).content
    assert not User.objects.filter(username="newstaff").exists()
