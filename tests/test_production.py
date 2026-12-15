from secrets import token_urlsafe

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.production import validate


def release():
    return dict(DEBUG=False, HTTPS_ONLY=True, SECRET_KEY=token_urlsafe(48),
                ALLOWED_HOSTS=["pos.example.org"], RAZORPAY_MOCK=False,
                DATABASES={"default": {"ENGINE": "django.db.backends.postgresql"}},
                EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
                EMAIL_HOST="smtp.example.org", EMAIL_USE_TLS=True,
                DEFAULT_FROM_EMAIL="pos@example.org")


def test_valid_release():
    validate(release())


@pytest.mark.parametrize("unsafe", [
    dict(DEBUG=True), dict(HTTPS_ONLY=False), dict(SECRET_KEY="short"),
    dict(ALLOWED_HOSTS=["*"]), dict(ALLOWED_HOSTS=[]), dict(RAZORPAY_MOCK=True),
    dict(EMAIL_USE_TLS=False), dict(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend"),
    dict(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3"}}),
])
def test_refuse_unsafe_release(unsafe):
    with pytest.raises(ImproperlyConfigured):
        validate({**release(), **unsafe})
