from io import BytesIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from PIL import Image

from apps.accounts.models import User
from apps.menu.models import Category, ItemOption, MenuItem
from apps.menu.sample_v1 import load_samples
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, Membership, Tenant

pytestmark = pytest.mark.django_db
ROOT = "/t/cup/menu/"


@pytest.fixture
def cafe(client):
    tenant = Tenant.objects.create(name="Cup", slug="cup")
    with tenant_scope(tenant):
        user = User.objects.create_user("user")
        Membership.objects.create(user=user, role="manager")
        client.force_login(user)
        yield tenant


@pytest.fixture
def data(cafe):
    group = Category.objects.create(name="Breakfast")
    return dict(name="Omelette", code="eg1", category=group.pk, price="80.50", gst_rate=5,
                hsn="1234", diet="non-veg", description="With toast", available="on")


def test_categories(client, cafe):
    url = ROOT + "category/"
    assert client.get(url).status_code == 200
    assert client.post(url, dict(name="Tea", position=3)).url == ROOT
    assert client.post(url, dict(name="tea", position=1)).context["form"].errors
    cat = Category.objects.get()
    edit = f"{url}{cat.pk}/"
    assert client.post(edit, dict(name="Iced tea", position=1)).url == ROOT
    Category.objects.create(name="Coffee", position=2)
    assert Category.objects.first().name == "Iced tea"
    assert client.post(edit, {"action": "delete"}).url == ROOT
    assert not Category.objects.filter(pk=cat.pk).exists()


def test_item_workflow(client, data):
    assert client.get(ROOT + "item/").status_code == 200
    image = BytesIO()
    Image.new("RGB", (12, 12)).save(image, "PNG")
    upload = SimpleUploadedFile("food.png", image.getvalue())
    assert client.post(ROOT + "item/", dict(data, image=upload)).url == ROOT
    item = MenuItem.objects.get()
    assert item.code == "EG1"
    url = f"{ROOT}item/{item.pk}/"
    assert client.get(url + "photo/")["Content-Type"] == "image/png"
    assert client.get(url).status_code == 200
    assert client.post(ROOT + "item/", data).context["form"].errors
    assert client.post(url, dict(data, price="100", remove_image=True)).url == ROOT
    assert AuditEvent.objects.get().action == "item.price"
    assert client.get(url + "photo/").status_code == 404
    client.post(url, {"action": "toggle"})
    filters = dict(q="eg1", category=item.category_id, status="no")
    assert b"Omelette" in client.get(ROOT, filters).content
    assert b"Omelette" not in client.get(ROOT, {"status": "yes"}).content
    assert client.post(url, {"action": "delete"}).url == ROOT
    assert client.get(url).status_code == 404
    assert MenuItem.objects.get().archived
    result = client.post(f"{ROOT}category/{item.category_id}/", {"action": "delete"}, follow=True)
    assert b"Category is used" in result.content


@pytest.mark.parametrize("key,value", [
    ("price", "-1"), ("price", "0.123"), ("code", "bad code"),
    ("gst_rate", "99"), ("diet", "egg"), ("hsn", "abc"),
    ("image", SimpleUploadedFile("bad.png", b"not a photo")),
])
def test_invalid_item(client, data, key, value):
    response = client.post(ROOT + "item/", {**data, key: value})
    assert key in response.context["form"].errors
    assert not MenuItem.objects.exists()


def test_options(client, data):
    client.post(ROOT + "item/", data)
    url = f"{ROOT}item/{MenuItem.objects.get().pk}/option/"
    for kind in ["variant", "addon"]:
        values = dict(kind=kind, name="Double", price=25)
        assert client.post(url, values).url == ROOT
        assert client.post(url, values).context["form"].errors
        option = ItemOption.objects.get(kind=kind)
        edit = f"{url}{option.pk}/"
        assert client.post(edit, dict(values, price=35)).url == ROOT
        assert b"Double" in client.get(ROOT).content
        assert client.post(edit, {"action": "delete"}).url == ROOT
    assert not ItemOption.objects.exists()


def test_permissions(client, data):
    with tenant_scope(Tenant.objects.create(name="Other", slug="other")):
        group = Category.objects.create(name="private")
    assert client.get(f"{ROOT}category/{group.pk}/").status_code == 404
    response = client.post(ROOT+"item/", dict(data, category=group.pk))
    assert "category" in response.context["form"].errors
    with pytest.raises(PermissionDenied):
        MenuItem.objects.create(**dict(data, category=group))
    Membership.objects.update(role="cashier")
    for path in ["", "item/", "prices/", "import/", "sample.csv", "prices.csv", "category/"]:
        assert client.get(ROOT+path).status_code == 403
    assert client.post(ROOT+"item/", data).status_code == 403


def send_csv(client, content, path="import/"):
    return client.post(ROOT+path, {"file": SimpleUploadedFile("data.csv", content)})


def test_csv(client, cafe):
    Membership.objects.update(role="owner")
    sample = client.get(ROOT+"sample.csv").content
    assert client.get(ROOT+"import/").status_code == 200
    assert send_csv(client, sample+b"Tea,xx,Chai,-1,5,veg,,\n").context["form"].errors
    assert not Category.objects.exists()
    assert send_csv(client, sample).url == ROOT
    assert send_csv(client, sample).context["form"].errors
    prices = client.get(ROOT+"prices.csv").content
    assert b"MOCHA,160.00" in prices
    new = prices.replace(b"160.00", b"99.00")
    for bad in (b"BAD,9", b"mocha,8", b"wrong"):
        assert send_csv(client, new+bad, "prices/").context["form"].errors
        assert MenuItem.objects.get().price == 160
    assert send_csv(client, new, "prices/").url == ROOT
    assert MenuItem.objects.get().price == 99
    assert AuditEvent.objects.get().action == "menu.price"
    assert AuditEvent.objects.get().detail == "INR 160.00 → 99.00"


@pytest.mark.parametrize("content", [b"wrong", b"\xff", b"code,price\n"])
def test_bad_prices(client, cafe, content):
    assert send_csv(client, content, "prices/").context["form"].errors


def test_seed(monkeypatch, settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    monkeypatch.setenv("DEMO_PASSWORD", "example-Test8910!")
    call_command("seed_demo")
    call_command("seed_demo")
    cafe = Tenant.objects.get()
    with tenant_scope(cafe):
        assert Membership.objects.count() == 3
        assert MenuItem.objects.count() == 20
        assert ItemOption.objects.count() == 16
        MenuItem.objects.update(price=123)
        load_samples(cafe)
        assert MenuItem.objects.get(code="S11").price == 123
    monkeypatch.delenv("DEMO_PASSWORD")
    with pytest.raises(CommandError):
        call_command("seed_demo")


def test_queryset_archive(client, data):
    client.post(ROOT + "item/", data)
    assert MenuItem.objects.all().delete()[0] == 1
    assert MenuItem.objects.get().archived
