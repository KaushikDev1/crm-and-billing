from decimal import Decimal

import pytest

from apps.accounts.models import User
from apps.billing.services.catalog import Selection, quote_menu
from apps.menu.models import ItemOption, MenuItem
from apps.menu.sample_v1 import load_samples
from apps.tenants.context import tenant_scope
from apps.tenants.models import CafeSettings, Membership, Tenant

pytestmark = pytest.mark.django_db
URL = "/t/bean/pricing/"


@pytest.fixture
def coffee(client):
    cafe = Tenant.objects.create(name="Bean", slug="bean")
    with tenant_scope(cafe):
        owner = User.objects.create_user("owner")
        Membership.objects.create(user=owner, role="owner")
        client.force_login(owner)
        CafeSettings.objects.create(business_name="Bean", phone="9999999999", complete=True,
                                    gstin="27AAPFU0939F1ZV", gst_enabled=True, inclusive=False,
                                    service_charge=Decimal("10.00"))
        load_samples(cafe)
        yield MenuItem.objects.get(code="S11")


def test_options_and_cafe_settings(coffee):
    size = coffee.options.get(name="Large")
    extra = coffee.options.get(kind="addon")
    choice = Selection(coffee.pk, 2, variant_id=size.pk, addon_ids=(extra.pk,))
    bill = quote_menu([choice], interstate=True, round_rupees=False)
    assert bill.subtotal == 340
    assert bill.tax.service_charge == 34
    assert bill.tax.igst == Decimal("18.70")
    assert bill.grand_total == Decimal("392.70")
    CafeSettings.objects.update(inclusive=True, service_charge=0)
    assert quote_menu([choice], interstate=False).grand_total == 340
    CafeSettings.objects.update(gst_enabled=False)
    assert quote_menu([choice], interstate=False).tax.total_tax == 0


def test_reject_invalid_options(coffee):
    addon = coffee.options.get(kind="addon")
    other = ItemOption.objects.exclude(item=coffee).first()
    for choice in (Selection(coffee.pk, variant_id=addon.pk),
                   Selection(coffee.pk, addon_ids=(addon.pk, addon.pk)),
                   Selection(coffee.pk, variant_id=other.pk),
                   Selection(-1)):
        with pytest.raises(ValueError):
            quote_menu([choice], interstate=False)
    coffee.available = False
    coffee.save()
    with pytest.raises(ValueError):
        quote_menu([Selection(coffee.pk)], interstate=False)


def test_foreign_and_archived_items(client, coffee):
    with tenant_scope(Tenant.objects.create(name="Second", slug="second")):
        load_samples(Tenant.objects.get(slug="second"))
        foreign = MenuItem.objects.first()
    coffee.delete()
    for item in (coffee, foreign):
        with pytest.raises(ValueError):
            quote_menu([Selection(item.pk)], interstate=False)
        assert client.post(URL, payload(item.pk)).context["rows"].errors[0]["item"]


def payload(pk):
    return {"form-TOTAL_FORMS": 3, "form-INITIAL_FORMS": 0,
            "form-0-item": pk, "form-0-quantity": 2, "form-0-kind": "fixed",
            "form-0-amount": "10", "form-1-quantity": 1, "form-1-kind": "fixed",
            "form-2-quantity": 1, "form-2-kind": "fixed", "supply": "intra",
            "amount": "10", "kind": "percent", "rounding": "on",
            "form-0-price": "0", "gst_rate": 0}


def test_preview_uses_database_prices(client, coffee):
    assert client.get(URL).status_code == 200
    response = client.post(URL, payload(coffee.pk))
    bill = response.context["quote"]
    assert bill.subtotal == 180
    assert bill.discount == 27
    assert bill.tax.total_tax == Decimal("8.42")
    assert bill.grand_total == 177
    assert "Grand total ₹177.00" in response.content.decode()
    invalid = client.post(URL, dict(payload(coffee.pk), amount="120"))
    assert invalid.context["bill"].non_field_errors() and invalid.context["quote"] is None
    Membership.objects.update(role="manager")
    assert client.get(URL).status_code == 200
    Membership.objects.update(role="cashier")
    assert client.get(URL).status_code == client.post(URL, payload(coffee.pk)).status_code == 403
    client.logout()
    assert client.get(URL).status_code == 404
