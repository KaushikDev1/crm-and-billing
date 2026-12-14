from contextlib import contextmanager
from contextvars import ContextVar

from django.core.exceptions import PermissionDenied


_current = ContextVar("tenant_id", default=None)


def tenant_id():
    return _current.get()


@contextmanager
def tenant_scope(tenant):
    """Enter only after authorizing access, or from trusted provisioning code."""
    if tenant.pk is None or tenant._state.adding:
        raise ValueError("A saved tenant is required")
    token = _current.set(tenant.pk)
    try:
        yield
    finally:
        _current.reset(token)


def check_tenant(pk):
    if pk is None or pk != tenant_id():
        raise PermissionDenied("Tenant context mismatch")
