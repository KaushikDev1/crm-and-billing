"""Fail closed on development settings in the HTTPS stack."""
import re

from django.core.exceptions import ImproperlyConfigured


def validate(config):
    secret = config["SECRET_KEY"]
    hosts = config["ALLOWED_HOSTS"]
    if config["DEBUG"] or not config["HTTPS_ONLY"]:
        raise ImproperlyConfigured("Production requires DEBUG=False and HTTPS_ONLY=True.")
    if len(secret) < 50 or len(set(secret)) < 5 or secret.startswith("django-insecure-"):
        raise ImproperlyConfigured("Generate a new production SECRET_KEY.")
    if not hosts or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host) for host in hosts):
        raise ImproperlyConfigured("Production requires explicit hostnames.")
    if config["DATABASES"]["default"]["ENGINE"] != "django.db.backends.postgresql":
        raise ImproperlyConfigured("Production requires PostgreSQL.")
    if config["RAZORPAY_MOCK"]:
        raise ImproperlyConfigured("Mock subscriptions must be disabled in production.")
    if (config["EMAIL_BACKEND"] != "django.core.mail.backends.smtp.EmailBackend"
            or not config["EMAIL_USE_TLS"] or config["EMAIL_HOST"] in ("", "localhost")
            or config["DEFAULT_FROM_EMAIL"].endswith("@localhost")):
        raise ImproperlyConfigured("Configure SMTP with TLS and a sender address for production.")
