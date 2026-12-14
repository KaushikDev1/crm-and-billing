import pytest
from django.db import OperationalError
from django.urls import reverse


def test_home(client):
    response = client.get(reverse("home"))
    assert response.status_code == 200
    assert {"home.html", "base.html"} <= {t.name for t in response.templates}
    assert b"/static/vendor/bootstrap%405" in response.content


@pytest.mark.django_db
def test_health(client):
    response = client.get(reverse("health"))
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "no-store" in response["Cache-Control"]


def test_database_failure(client, monkeypatch):
    def unavailable():
        raise OperationalError("private details")

    monkeypatch.setattr("apps.core.views.connection.cursor", unavailable)
    response = client.get(reverse("health"))
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_health_read_only(client):
    assert client.post(reverse("health")).status_code == 405


@pytest.mark.django_db
def test_custom_user(client, django_user_model):
    assert django_user_model._meta.label == "accounts.User"
    user = django_user_model.objects.create_user("staff", password="test-only")
    assert user.password != "test-only"
    assert user.check_password("test-only")
    client.force_login(user)
    assert client.get(reverse("admin:index")).status_code == 302


def test_admin_users(admin_client):
    assert admin_client.get(reverse("admin:accounts_user_changelist")).status_code == 200
