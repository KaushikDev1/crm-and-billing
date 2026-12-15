from unittest.mock import MagicMock

import pytest
from django.core.exceptions import ImproperlyConfigured
from config.supabase import database, select_private_schema as handler

URI = "postgresql://postgres.example:a%40b@aws-0-example.pooler.supabase.com:5432/postgres"


def test_pooler():
    db = database(URI)["default"]
    assert db["PASSWORD"] == "a@b"
    assert db["OPTIONS"]["sslmode"] == "require"
    conn = MagicMock(alias="default")
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = (None,)
    with pytest.raises(ImproperlyConfigured):
        handler(None, conn)
    cursor.fetchone.return_value = ("cafe_pos",)
    handler(None, conn)


@pytest.mark.parametrize("uri", [URI.replace("5432", "6543"), URI.replace(".com", ".com.invalid")])
def test_wrong_endpoint(uri):
    with pytest.raises(ImproperlyConfigured):
        database(uri)
