import csv
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from io import StringIO
from threading import Barrier
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection, connections
from django.test import Client

from apps.accounts.models import User
from apps.billing.models import Bill, BillAdjustment, Payment
from apps.menu.models import MenuItem
from apps.menu.sample_v1 import load_samples
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, CafeSettings, Membership, Shift, Tenant

pytestmark = pytest.mark.django_db
ROOT = "/t/cup/bills/"


@pytest.fixture
def sale(client):
    cafe = Tenant.objects.create(name="Cup", slug="cup")
    with tenant_scope(cafe):
        for role in Membership.Role.values:
            Membership.objects.create(user=User.objects.create_user(role), role=role)
        cashier = User.objects.get(username="cashier")
        Shift.objects.create(user=cashier)
        client.force_login(cashier)
        CafeSettings.objects.create(business_name="Cup", phone="1234567890")
        load_samples(cafe)
        cart = dict(mode="dine", name="=1+1", phone="+919123456789",
                    lines=[dict(id=MenuItem.objects.get(code="S11").pk, qty=2)])
        token = client.post("/t/cup/pos/", {"action": "review", "cart": json.dumps(cart)}).json()["token"]
        payments = [dict(mode="cash", amount="80"), dict(mode="upi", amount="100", reference="ref1")]
        assert client.post("/t/cup/pos/pay/", {"token": token, "payments": json.dumps(payments)}).status_code == 200
        client.force_login(User.objects.get(username="manager"))
        return Bill.objects.get()


def detail(bill):
    return f"{ROOT}{bill.pk}/"


def post(client, bill, kind="refund", revision=0, **kwargs):
    return client.post(detail(bill), {"kind": kind, "revision": revision, "confirm": "on", **kwargs})


def export(client, **params):
    response = client.get(ROOT, {"format": "csv", **params})
    assert response.status_code == 200
    return list(csv.DictReader(StringIO(response.content.decode())))


def test_search_split_filters_and_safe_csv(client, sale):
    assert sale.number.encode() in client.get(ROOT).content
    assert b"Espresso" in client.get(detail(sale)).content
    for q in (sale.number.lower(), "34567"):
        for mode in ("split", "cash", "upi"):
            rows = export(client, q=q, cashier=sale.cashier_id, status="paid", payment=mode)
            assert len(rows) == 1
            assert rows[0]["Customer"] == "'=1+1"
            assert rows[0]["Phone"].startswith("'+91")
            assert rows[0]["Net INR"] == "180.00"
    assert export(client, q="unrelated") == export(client, payment="card") == []
    assert client.get(ROOT, {"cashier": "unknown"}).status_code == 400
    assert client.get(ROOT, {"start": "2026-03-02", "end": "2026-03-01"}).status_code == 400


def test_partial_then_full_and_replay(client, sale):
    assert post(client, sale, amount="0.01", reason="Test").status_code == 302
    assert post(client, sale, amount="0.01").status_code == 400
    assert post(client, sale, "cancel", revision=1, reason="no").status_code == 400
    assert post(client, sale, revision=1, amount="180").status_code == 400
    row = export(client, status="partial", payment="split")[0]
    assert row["Refunded INR"] == "0.01" and row["Net INR"] == "179.99"
    assert post(client, sale, revision=1, amount="179.99").status_code == 302
    assert post(client, sale, revision=2, amount="1").status_code == 400
    assert export(client, status="refunded")[0]["Net INR"] == "0.00"
    assert not export(client, status="paid")
    assert b"REFUNDED" in client.get(f"/t/cup/invoice/{sale.pk}/").content
    assert b"Record refund" not in client.get(detail(sale)).content
    with tenant_scope(sale.tenant):
        assert AuditEvent.objects.filter(action="bill.refund", subject_id=sale.pk).count() == 2
        assert sum(p.amount for p in Payment.objects.all()) == 180
        assert Bill.objects.get().snapshot == sale.snapshot
        with pytest.raises(PermissionDenied):
            BillAdjustment.objects.update(amount=0)


@pytest.mark.parametrize("value", ["", "0", "-5", "180.01", "0.005", "NaN", "Infinity"])
def test_invalid_refund(client, sale, value):
    assert post(client, sale, amount=value).status_code == 400
    assert export(client)[0]["Status"] == "Paid"


def test_cancel_owner(client, sale):
    client.force_login(User.objects.get(username="owner"))
    assert post(client, sale, "cancel", reason="  ").status_code == 400
    assert post(client, sale, "cancel", reason="bad", confirm="").status_code == 400
    assert post(client, sale, "cancel", reason="Duplicate order").status_code == 302
    assert post(client, sale, "cancel", reason="Duplicate order", revision=1).status_code == 400
    assert post(client, sale, revision=1, amount="1").status_code == 400
    assert b"Duplicate order" in client.get(detail(sale)).content
    assert export(client, status="cancelled")[0]["Net INR"] == "0.00"
    receipt = f"/t/cup/invoice/{sale.pk}/"
    assert b"CANCELLED" in client.get(receipt).content
    assert b"".join(client.get(receipt+"?format=pdf").streaming_content).startswith(b"%PDF")
    with tenant_scope(sale.tenant):
        entry = BillAdjustment.objects.get()
        assert entry.approver_name == "owner"
        assert AuditEvent.objects.get(action="bill.cancel").actor_id == entry.approved_by_id


def test_cashier_shift_scope_and_tenant_boundary(client, sale):
    client.force_login(sale.cashier)
    assert sale.number.encode() in client.get(ROOT).content
    assert client.get(detail(sale)).status_code == 200
    assert client.get(ROOT+"?format=csv").status_code == 403
    assert post(client, sale, amount="1").status_code == 403
    assert post(client, sale, "cancel", reason="bad").status_code == 403
    with tenant_scope(sale.tenant):
        Shift.objects.update(closed=datetime.now(timezone.utc))
    assert sale.number.encode() not in client.get(ROOT).content
    assert client.get(detail(sale)).status_code == 404
    assert client.get(f"/t/cup/invoice/{sale.pk}/").status_code == 404
    with tenant_scope(Tenant.objects.create(name="Tea", slug="tea")):
        Membership.objects.create(user=sale.cashier, role="owner")
    other = "/t/tea/bills/"
    assert sale.number.encode() not in client.get(other+"?format=csv").content
    assert client.post(f"{other}{sale.pk}/", {"kind":"refund","amount":1,"confirm":"on","revision":0}).status_code == 404
    client.logout()
    assert client.get(ROOT).status_code == 404


def test_local_date_boundaries_and_pagination(client, sale):
    with tenant_scope(sale.tenant):
        for index in range(22):
            # 18:30 UTC begins the next business day in Asia/Kolkata.
            issued = datetime(2024, 8, 1, 18, 29 + index, tzinfo=timezone.utc)
            Bill.objects.create(number=f"TEST-{index}", checkout_id=uuid4(), cashier=sale.cashier,
                                shift=sale.shift, issued=issued, snapshot=sale.snapshot, total=Decimal(180))
    filters = dict(start="2024-08-02", end="2024-08-02", q="TEST-")
    first = client.get(ROOT, filters)
    assert len(first.context["page"]) == 20
    assert b"page=2" in first.content
    assert len(client.get(ROOT, dict(filters, page=2)).context["page"]) == 1
    assert len(export(client, **filters)) == 21


def test_atomic_audit_failure(client, sale, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError
    monkeypatch.setattr(AuditEvent, "save", fail)
    with pytest.raises(RuntimeError):
        post(client, sale, amount="10")
    with tenant_scope(sale.tenant):
        assert not BillAdjustment.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_competing_approvals(sale):
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL row locking test")
    barrier = Barrier(2)

    def worker(role):
        try:
            browser = Client()
            browser.force_login(User.objects.get(username=role))
            barrier.wait(timeout=10)
            return post(browser, sale, amount="80").status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(worker, ["owner", "manager"])) == [302, 400]
    with tenant_scope(sale.tenant):
        assert BillAdjustment.objects.get().amount == 80


def test_unconfirmed_refund_retains_amount_and_requires_csrf(client, sale):
    response = post(client, sale, amount="13.42", reason="Wrong item", confirm="no")
    assert response.status_code == 400
    assert b'value="13.42"' in response.content and b"Wrong item" in response.content
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.cookies.update(client.cookies)
    assert post(csrf_client, sale, amount="10").status_code == 403
    assert export(client)[0]["Status"] == "Paid"


def test_single_full_refund(client, sale):
    assert post(client, sale, amount="180").status_code == 302
    assert export(client, status="refunded")[0]["Refunded INR"] == "180.00"
    assert not export(client, status="partial")


def test_backup_after_adjustment(client, sale):
    from io import BytesIO
    from zipfile import ZipFile

    post(client, sale, amount="50")
    client.force_login(User.objects.get(username="owner"))
    response = client.post("/t/cup/audit/backup/")
    archive = ZipFile(BytesIO(b"".join(response.streaming_content)))
    assert json.loads(archive.read("bill.jsonl"))["number"] == sale.number
    assert json.loads(archive.read("billadjustment.jsonl"))["amount"] == "50.00"
    assert len(archive.read("payment.jsonl").splitlines()) == 2
    assert b"INR 50.00" in archive.read("auditevent.jsonl")
