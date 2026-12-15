"""Opt-in settings for the Supabase session pooler."""
from urllib.parse import unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured


def database(uri):
    url = urlsplit(uri)
    if not (
        url.scheme in {"postgresql", "postgres"}
        and url.hostname and url.hostname.endswith(".pooler.supabase.com")
        and url.port == 5432 and url.username and url.password
        and url.path == "/postgres" and not url.fragment
    ):
        raise ImproperlyConfigured("Use the Supabase Session pooler URI on port 5432.")

    return {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": url.hostname, "PORT": url.port, "NAME": "postgres",
        "USER": unquote(url.username), "PASSWORD": unquote(url.password),
        "OPTIONS": {"sslmode": "require", "connect_timeout": 10},
        "CONN_MAX_AGE": 0,
    }}


def select_private_schema(sender, connection, **kwargs):
    if connection.alias == "default":
        with connection.cursor() as cursor:
            cursor.execute("SET search_path TO cafe_pos")
            cursor.execute("SELECT current_schema()")
            if cursor.fetchone() != ("cafe_pos",):
                raise ImproperlyConfigured("Create the private cafe_pos schema first.")
