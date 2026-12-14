import csv
import json
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core import mail
from django.test import Client
from django.utils import timezone
from kombu.exceptions import OperationalError

from apps.accounts.models import User
from apps.billing.models import Bill
from apps.billing.services.history import approve
from apps.menu.models import MenuItem
from apps.menu.sample_v1 import load_samples
from apps.reports.models import ReportExport
from apps.reports.sales import sales_report
from apps.reports.tasks import prepare_report
from apps.tenants.context import tenant_scope
from apps.tenants.models import CafeSettings, Membership, Shift, Tenant

pytestmark = pytest.mark.django_db
URL = "/t/beans/reports/"


@pytest.fixture
def cafe(client):
    tenant = Tenant.objects.create(name="Beans", slug="beans")
    with tenant_scope(tenant):
        for role in Membership.Role.values:
            user = User.objects.create_user(role, email=f"{role}@example.org")
            Membership.objects.create(user=user, role=role)
        Shift.objects.create(user=user)
        CafeSettings.objects.create(business_name="Beans", phone="9876543210",
                                    gst_enabled=True, gstin="27AAPFU0939F1ZV", inclusive=False)
        load_samples(tenant)
        client.force_login(User.objects.get(username="owner"))
        yield tenant


def sale(client, code, qty, *, cashier="cashier", discount="0", split=False):
    client.force_login(User.objects.get(username=cashier))
    cart = dict(mode="dine", discount=discount,
                lines=[dict(id=MenuItem.objects.get(code=code).pk, qty=qty)])
    review = client.post("/t/beans/pos/", {"action": "review", "cart": json.dumps(cart)}).json()
    payments = [dict(mode="cash", amount="500")]
    if split:
        payments.append(dict(mode="upi", amount="60", reference="Ref123"))
    response = client.post("/t/beans/pos/pay/", dict(token=review["token"], payments=json.dumps(payments)))
    assert response.status_code == 200
    client.force_login(User.objects.get(username="owner"))
    return Bill.objects.get(number=response.json()["number"])


def adjust(bill, kind, amount=None, revision=0):
    approve(actor=User.objects.get(username="owner"), bill_id=bill.pk, revision=revision,
            kind=kind, amount=amount, reason="Test")


def test_report_reconciliation(cafe, client):
    first = sale(client, "S11", 2, discount="10", split=True)  # 170 + 8.50 -> 179
    second = sale(client, "S21", 1, cashier="manager")       # 50 + 2.50 -> 53
    adjust(sale(client, "S12", 1), "cancel")
    adjust(first, "refund", Decimal("12.41"))
    adjust(first, "refund", Decimal("0.01"), 1)
    adjust(second, "refund", Decimal("53"))
    MenuItem.objects.update(name="Current item", price=999)
    result = client.get(URL)
    assert result.status_code == 200
    report = result.context["report"]
    total = report.total
    assert total.issued == 3 and total.bills == 2
    assert total.cancelled == 1 and total.cancelled_amount == 126
    assert total.billed == 232 and total.refunds == Decimal("65.42")
    assert total.net == Decimal("166.58") and total.average == Decimal("83.29")
    assert total.discount == 10 and total.gst == 11
    assert report.payments["CASH"].amount == 172
    assert report.payments["UPI"].amount == 60
    assert report.items["Espresso (S11)"].units == 2
    assert report.categories["Coffee"].amount == Decimal("178.50")
    assert report.cashiers["cashier"].net == total.net
    assert report.cashiers["manager"].net == 0
    assert report.shifts[f"#{first.shift_id} · cashier"].net == total.net
    assert report.shifts["No shift · manager"].refunds == 53
    assert sum(day.net for day in report.periods.values()) == total.net
    assert len(report.chart["labels"]) == 7


@pytest.mark.parametrize("interval,labels", [
    ("day", ["2024-03-31", "2024-04-01"]),
    ("week", ["2024-03-25", "2024-04-01"]),
    ("month", ["2024-03", "2024-04"]),
])
def test_periods_and_local_dates(cafe, client, interval, labels):
    from datetime import datetime, timezone as tz
    from uuid import uuid4

    for i, minute in enumerate([29, 30]):
        Bill.objects.create(
            issued=datetime(2024, 3, 31, 18, minute, tzinfo=tz.utc), total=10 + i,
            cashier=User.objects.get(username="owner"), checkout_id=uuid4(), number=f"X{i}",
            snapshot=dict(cashier="owner", discount="0", gst="0", lines=[]),
        )
    report = sales_report(date(2024, 3, 31), date(2024, 4, 1), interval)
    assert list(report.periods) == labels
    assert report.periods[labels[1]].net == 11
    assert sales_report(date(2024, 4, 1), date(2024, 4, 1), interval).total.net == 11


def test_empty_and_invalid(cafe, client):
    result = client.get(URL)
    assert result.context["report"].total.average == 0
    assert b"No bills issued" in result.content
    for data in ({"interval": "bad"}, {"start": "bad"}, {"start":"2025-05-01","end":"2024-05-01"}):
        assert client.get(URL, data).status_code == 400
    assert client.post(URL, {"action": "other"}).status_code == 400


def test_exports(cafe, client):
    sale(client, "S11", 2)
    response = client.get(URL, {"format": "csv"})
    rows = list(csv.reader(StringIO(response.content.decode())))
    assert ["Net sales", "189.00"] in rows
    assert ["Espresso (S11)", "2", "189.00"] in rows
    assert ["CASH", "1", "189.00"] in rows
    pdf = client.get(URL, {"format":"pdf"})
    assert pdf["Content-Type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
    yesterday = timezone.localdate() - timedelta(days=1)
    assert b"Espresso" not in client.get(URL, {"format":"csv", "end":yesterday}).content


def test_access_and_cross_tenant(cafe, client):
    sale(client, "S11", 1)
    with tenant_scope(Tenant.objects.create(name="Other", slug="other")):
        Membership.objects.create(user=User.objects.get(username="owner"), role="manager")
        assert b"Espresso" not in client.get("/t/other/reports/?format=csv").content
    client.force_login(User.objects.get(username="cashier"))
    for query in ("", "?format=csv", "?format=pdf"):
        assert client.get(URL+query).status_code == 403
    assert client.post(URL, {"action":"email"}).status_code == 403
    client.logout()
    assert client.get(URL).status_code == 404


@pytest.mark.parametrize("action", ["queue", "email"])
def test_worker_pdf_and_email(cafe, client, monkeypatch, action):
    sale(client, "S11", 1)
    monkeypatch.setattr(prepare_report, "delay", prepare_report.run)
    response = client.post(URL, {"action":action, "recipient":"ignored@example.com"})
    assert response.status_code == 302
    job = ReportExport.objects.get()
    assert job.state == "ready" and job.emailed == (action == "email")
    prepare_report.run(cafe.pk, job.pk)
    link = f"{URL}{job.pk}/pdf/"
    assert client.get(link).content == bytes(job.pdf)
    if action == "email":
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == ["owner@example.org"]
        assert mail.outbox[0].attachments[0].content == bytes(job.pdf)
    else:
        assert not mail.outbox
    client.force_login(User.objects.get(username="manager"))
    assert client.get(link).status_code == 404
    assert client.get(URL).status_code == 200


def test_access_revoked_before_job(cafe, client, monkeypatch):
    monkeypatch.setattr(prepare_report, "delay", lambda *args: None)
    client.post(URL, {"action":"email"})
    job = ReportExport.objects.get()
    Membership.objects.filter(role="owner").update(is_active=False)
    prepare_report.run(cafe.pk, job.pk)
    job.refresh_from_db()
    assert job.state == "failed" and not job.pdf and not mail.outbox


def test_queue_offline_and_missing_email(cafe, client, monkeypatch):
    def broken(*args):
        raise OperationalError("Unavailable")
    monkeypatch.setattr(prepare_report, "delay", broken)
    assert b"Queue unavailable" in client.post(URL, {"action":"queue"}, follow=True).content
    assert ReportExport.objects.get().state == "failed"
    User.objects.filter(username="owner").update(email="")
    assert client.post(URL, {"action":"email"}).status_code == 400
    assert Client(enforce_csrf_checks=True).post(URL, {"action":"queue"}).status_code == 403


def test_dashboard_assets_match_integrity_hashes_without_cdn(cafe, client):
    import base64
    import hashlib
    import re

    page = client.get(URL).content.decode()
    assets = re.findall(r'(?:href|src)="(/static/vendor/[^"]+)"\s+integrity="sha384-([^"]+)"', page)
    assert len(assets) == 2
    for url, expected in assets:
        response = client.get(url)
        assert response.status_code == 200
        digest = hashlib.sha384(b"".join(response.streaming_content)).digest()
        assert base64.b64encode(digest).decode() == expected
