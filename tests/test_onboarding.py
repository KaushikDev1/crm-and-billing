from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from PIL import Image

from apps.accounts.models import User
from apps.menu.models import MenuItem
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, CafeSettings, Membership, Tenant

pytestmark = pytest.mark.django_db
PASSWORD = "Coffee-test-4928!"
SIGNUP = dict(cafe="Blue Bean", first_name="Anita Rao", email="Owner@example.org",
              phone="+919876543210", password1=PASSWORD, password2=PASSWORD)
DETAILS = dict(business_name="Blue Bean Ltd", address="Mumbai", phone="9812345678",
               gstin="27aapfu0939f1zv", fssai="12345678901234")
ROOT = "/t/blue-bean/"
PROFILE = ROOT + "setup/profile/"
BILLING = ROOT + "setup/billing/"


@pytest.fixture
def cafe(client):
    assert client.post("/signup/", SIGNUP).url == PROFILE
    tenant = Tenant.objects.get()
    with tenant_scope(tenant):
        yield tenant


def test_full_setup(client, cafe):
    member = Membership.objects.get()
    assert member.role == "owner" and member.user.check_password(PASSWORD)
    assert member.user.username == "owner@example.org"
    assert not member.user.is_staff
    assert client.get(BILLING).url == PROFILE
    form = client.get(PROFILE).context["form"]
    assert not form.is_bound and form["phone"].value() == SIGNUP["phone"]
    assert client.post(PROFILE, DETAILS).url == BILLING
    assert client.get(BILLING).status_code == 200
    assert client.post(BILLING, dict(gst_enabled="on", gst_rate=12, inclusive="on",
                                     printer="58", service_charge="2.50", footer="Thanks",
                                     sample_menu="on")).url == ROOT
    settings = CafeSettings.objects.get()
    assert settings.complete and settings.sample_menu and settings.inclusive
    assert MenuItem.objects.count() == 20
    assert settings.gstin == DETAILS["gstin"].upper() and settings.gst_enabled
    assert settings.gst_rate == 12 and str(settings.service_charge) == "2.50"
    assert settings.printer == "58" and settings.footer == "Thanks"
    assert client.get(BILLING).context["form"]["printer"].value() == "58"
    assert AuditEvent.objects.count() == 3
    assert "gstin" in client.post(PROFILE, dict(DETAILS, gstin="")).context["form"].errors
    client.logout()
    response = client.post("/login/", dict(cafe=cafe.slug, username=member.user.username,
                                           method="password", credential=PASSWORD), follow=True)
    assert b"Cafe settings" in response.content


def test_duplicates(client, cafe):
    for changes in ({"email": "other@example.org"}, {"cafe": "Other"}):
        assert client.post("/signup/", dict(SIGNUP, **changes)).context["form"].errors
    assert User.objects.count() == Tenant.objects.count() == 1


def test_rollback(client, monkeypatch):
    def fail(*args, **kwargs):
        raise IntegrityError
    monkeypatch.setattr(CafeSettings, "save", fail)
    assert client.post("/signup/", SIGNUP).context["form"].non_field_errors()
    assert not Tenant.objects.exists() and not User.objects.exists()


@pytest.mark.parametrize("field,value", [
    ("phone", "123"), ("fssai", "123"), ("gstin", "27AAPFU0939F1ZA"),
    ("gstin", "bad"), ("logo", SimpleUploadedFile("bad.png", b"fake")),
    ("logo", SimpleUploadedFile("large.png", b"x" * 2100000)),
])
def test_invalid_profile(client, cafe, field, value):
    response = client.post(PROFILE, {**DETAILS, field: value})
    assert field in response.context["form"].errors
    assert not CafeSettings.objects.get().address


def test_logo_scope(client, cafe):
    image = BytesIO()
    Image.new("RGB", (640, 320)).save(image, "JPEG")
    logo = SimpleUploadedFile("test.jpg", image.getvalue())
    assert client.post(PROFILE, dict(DETAILS, logo=logo)).url == BILLING
    url = ROOT + "logo/"
    response = client.get(url)
    assert response["Content-Type"] == "image/png"
    assert Image.open(BytesIO(response.content)).size == (512, 256)
    assert client.get("/t/elsewhere/logo/").status_code == 404
    client.post(PROFILE, dict(DETAILS, remove_logo="on"))
    assert client.get(url).status_code == 404
    client.logout()
    assert client.get(url).status_code == 404


@pytest.mark.parametrize("role", ["manager", "cashier"])
def test_only_owner(client, cafe, role):
    member = Membership.objects.get()
    member.role = role
    member.save()
    assert client.get(PROFILE).status_code == 403
    assert client.post(BILLING, {}).status_code == 403


def test_billing_validation(client, cafe):
    client.post(PROFILE, dict(DETAILS, gstin=""))
    response = client.post(BILLING, dict(gst_enabled="on", gst_rate=99,
                                         printer="42", service_charge="101"))
    assert set(response.context["form"].errors) == {
        "gst_enabled", "gst_rate", "printer", "service_charge"
    }
    assert not CafeSettings.objects.get().complete
    assert client.post(BILLING, dict(printer="A4", gst_rate=0)).url == ROOT
    profile = CafeSettings.objects.get()
    assert profile.complete and not profile.inclusive and not profile.gst_enabled
