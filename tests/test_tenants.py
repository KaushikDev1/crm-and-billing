import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse

from apps.tenants.context import tenant_id, tenant_scope
from apps.tenants.models import Membership, Tenant

pytestmark = pytest.mark.django_db


@pytest.fixture
def cafes(django_user_model):
    a = Tenant.objects.create(name="Coffee House", slug="coffee-house")
    b = Tenant.objects.create(name="Tea Room", slug="tea-room")
    for cafe in (a, b):
        with tenant_scope(cafe):
            Membership.objects.create(user=django_user_model.objects.create_user(cafe.slug))
    return a, b


def test_workspace(client, cafes):
    a, b = cafes
    with tenant_scope(a):
        user = Membership.objects.get().user
    path = reverse("workspace", args=[a.slug])
    assert client.get(path).status_code == 404
    client.force_login(user)
    response = client.get(path)
    assert response.status_code == 200
    assert b"Coffee House" in response.content and b"Tea Room" not in response.content
    assert "no-store" in response["Cache-Control"]
    assert tenant_id() is None
    for slug in (b.slug, "missing", "bad.slug"):
        response = client.get(f"/t/{slug}/")
        assert response.status_code == 404
        assert b"Tea Room" not in response.content
    assert client.post(path).status_code == 405
    assert tenant_id() is None


def test_no_superuser_bypass(admin_client, cafes):
    assert admin_client.get("/t/tea-room/").status_code == 404


@pytest.mark.parametrize("disable", ["tenant", "membership"])
def test_revocation(client, cafes, disable):
    a, _ = cafes
    with tenant_scope(a):
        member = Membership.objects.get()
        client.force_login(member.user)
        obj = a if disable == "tenant" else member
        obj.is_active = False
        obj.save()
    assert client.get("/t/coffee-house/").status_code == 404


def test_missing_context(cafes):
    a, _ = cafes
    assert not Membership.objects.exists()
    assert not a.membership_set.exists()
    with pytest.raises(PermissionDenied):
        Membership.objects.create(tenant=a, user_id=1)


def test_nested_scopes_and_exception_cleanup(cafes):
    a, b = cafes
    with tenant_scope(a):
        member = Membership.objects.get()
        with pytest.raises(RuntimeError), tenant_scope(b):
            assert Membership.objects.get().tenant == b
            assert not member.user.memberships.exists()
            raise RuntimeError
        assert Membership.objects.get() == member
    assert tenant_id() is None


def test_cross_tenant_writes(cafes):
    a, b = cafes
    with tenant_scope(b):
        other = Membership.objects.get()
    with tenant_scope(a):
        assert not Membership.objects.filter(pk=other.pk).exists()
        assert Membership.objects.filter(pk=other.pk).update(is_active=False) == 0
        assert Membership.objects.filter(pk=other.pk).delete()[0] == 0
        with pytest.raises(PermissionDenied):
            Membership.objects.update(tenant=b)
        with pytest.raises(PermissionDenied):
            Membership.objects.create(tenant=b, user=other.user)
        with pytest.raises(PermissionDenied):
            Membership.objects.bulk_create([Membership(tenant=b, user=other.user)])
        with pytest.raises(PermissionDenied):
            other.delete()
        other.tenant = a
        with pytest.raises(PermissionDenied):
            other.save()
        with pytest.raises(IntegrityError), transaction.atomic():
            Membership(pk=other.pk, user=other.user).save()
    with tenant_scope(b):
        assert Membership.objects.get().is_active


def test_membership_unique_within_cafe(cafes):
    a, b = cafes
    with tenant_scope(a):
        user = Membership.objects.get().user
        with pytest.raises(IntegrityError), transaction.atomic():
            Membership.objects.create(user=user)
    with tenant_scope(b):
        Membership.objects.bulk_create([Membership(user=user)])
        assert Membership.objects.get(user=user).tenant == b


@pytest.mark.parametrize("slug", ["coffee-house", "With spaces", "", "bad_slug"])
def test_slug_validation(cafes, slug):
    with pytest.raises(ValidationError):
        Tenant.objects.create(name="Another", slug=slug)


def test_lazy_query_cannot_escape_scope(cafes):
    a, b = cafes
    with tenant_scope(a):
        pending = Membership.objects.all()
    with tenant_scope(b):
        with pytest.raises(PermissionDenied):
            list(pending)
        with pytest.raises(PermissionDenied):
            pending.update(is_active=False)
    with pytest.raises(PermissionDenied):
        pending.count()
