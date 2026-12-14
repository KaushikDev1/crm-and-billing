from contextlib import ExitStack

from django.http import Http404

from .context import tenant_scope
from .models import Tenant


class TenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Keep the scope through template rendering and unwind on errors too.
        with ExitStack() as stack:
            request._tenant_stack = stack
            return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        slug = view_kwargs.pop("tenant_slug", None)
        if slug is None:
            return
        if not request.user.is_authenticated:
            raise Http404
        try:
            tenant = Tenant.objects.get(
                slug=slug, is_active=True,
                membership__user=request.user, membership__is_active=True,
            )
        except Tenant.DoesNotExist:
            raise Http404 from None
        request.tenant = tenant
        request._tenant_stack.enter_context(tenant_scope(tenant))
