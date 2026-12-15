import csv
import hashlib
import json
from io import BytesIO, StringIO
from zipfile import ZipFile

import pytest
from django.core.exceptions import PermissionDenied
from django.core.management import call_command, CommandError
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.api.models import AccessToken
from apps.audit.backup import snapshot
from apps.menu.sample_v1 import load_samples
from apps.subscriptions.models import Subscription
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, CafeSettings, Membership, Tenant

pytestmark = pytest.mark.django_db
URL = "/t/beans/audit/"
ZIP = URL + "backup/"


@pytest.fixture
def cafe(client):
    with tenant_scope(Tenant.objects.create(name="Other", slug="other")):
        AuditEvent.objects.create(action="private.other")
        CafeSettings.objects.create(business_name="Other Secrets")
    with tenant_scope(Tenant.objects.create(name="Beans", slug="beans")) as tenant:
        user = User.objects.create_user("owner", password="hidden-pass")
        Membership.objects.create(user=user, role="owner", pin_hash="never-export-pin")
        CafeSettings.objects.create(business_name="Beans", logo_png=b"PNG")
        load_samples(tenant)
        client.force_login(user)
        AuditEvent.objects.create(action="login.failed")
        AuditEvent.objects.create(action="bill.create", actor_id=user.pk, subject_id=9, detail="INR 100")
        yield user


def test_filters(cafe, client):
    today = timezone.localdate()
    response = client.get(URL, dict(start=today, end=today, actor=cafe.pk, action="bill.create",
                                    subject=9, q="inr"))
    assert response.status_code == 200 and response.context["page"].paginator.count == 1
    assert b"INR 100" in response.content and b"private.other" not in response.content
    assert client.get(URL, dict(actor="none")).context["page"].paginator.count == 1
    for bad in [dict(start="2027-01-01", end="2026-01-01"), dict(end="9999-12-31"),
                dict(action="private.other"), dict(subject=-1), dict(actor="unknown")]:
        assert client.get(URL, bad).status_code == 400


def test_csv_and_pages(cafe, client):
    AuditEvent.objects.bulk_create([AuditEvent(action="staff.test", detail="=1+1") for _ in range(28)])
    assert len(client.get(URL, dict(page=2)).context["page"]) == 5
    response = client.get(URL, dict(format="csv", action="staff.test"))
    rows = list(csv.reader(StringIO(response.content.decode())))
    assert len(rows) == 29 and rows[1][-1] == "'=1+1"
    assert "no-store" in response["Cache-Control"]


def test_archive(cafe, client):
    client.post("/t/beans/api-access/", {"action": "issue"})
    digest = AccessToken.objects.get().digest
    Subscription.objects.update(ends_at=timezone.now())
    response = client.post(ZIP)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    archive = ZipFile(BytesIO(b"".join(response.streaming_content)))
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["cafe"] == "beans"
    assert manifest["files"]["menuitem.jsonl"]["rows"] == 20
    for filename, info in manifest["files"].items():
        data = archive.read(filename)
        assert len(data.splitlines()) == info["rows"]
        assert hashlib.sha256(data).hexdigest() == info["sha256"]
        for secret in (cafe.password, digest, "never-export-pin", "Other Secrets", "private.other"):
            assert secret.encode() not in data
    assert json.loads(archive.read("cafesettings.jsonl"))["logo_png"]["base64"] == "UE5H"
    assert AuditEvent.objects.get(action="backup.create").actor_id == cafe.pk


@pytest.mark.django_db(transaction=True)
def test_cli(cafe, tmp_path):
    file = tmp_path / "beans.zip"
    call_command("backup_cafe", "beans", str(file))
    assert file.stat().st_mode & 0o777 == 0o600
    assert ZipFile(file).testzip() is None
    for slug in ["beans", "unknown"]:
        with pytest.raises(CommandError):
            call_command("backup_cafe", slug, str(file))
    with pytest.raises(PermissionDenied):
        snapshot(Tenant.objects.get(slug="other"), BytesIO())


def test_permissions(cafe, client):
    assert client.get(ZIP).status_code == 405
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(cafe)
    assert browser.post(ZIP).status_code == 403
    assert client.get("/t/other/audit/").status_code == 404
    for role in ["manager", "cashier"]:
        Membership.objects.update(role=role)
        assert client.get(URL).status_code == client.get(URL+"?format=csv").status_code == 403
        assert client.post(ZIP).status_code == 403
    client.logout()
    assert client.get(URL).status_code == 404


def test_append_only(cafe):
    event = AuditEvent.objects.first()
    for attempt in (event.save, event.delete, AuditEvent.objects.all().delete,
                    lambda: AuditEvent.objects.update(action="changed")):
        with pytest.raises(PermissionDenied):
            attempt()
