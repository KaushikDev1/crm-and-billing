from contextlib import ExitStack

from django.http import Http404

from .context import tenant_scope
from django.utils.crypto import constant_time_compare

from .models import Membership, Tenant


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
        pin_id = request.session.get("pin_member")
        if not request.user.is_authenticated and not pin_id:
            raise Http404
        try:
            tenant = Tenant.objects.get(slug=slug, is_active=True)
            request._tenant_stack.enter_context(tenant_scope(tenant))
            members = Membership.objects.select_related("user").filter(
                is_active=True, user__is_active=True
            )
            if pin_id:
                member = members.get(pk=pin_id)
                if not constant_time_compare(member.pin_stamp(), request.session["pin_stamp"]):
                    raise Http404
                request.user = member.user
            else:
                member = members.get(user=request.user)
        except (Tenant.DoesNotExist, Membership.DoesNotExist):
            raise Http404 from None
        request.tenant = tenant
        request.member = member
        from apps.subscriptions.models import Subscription
        from django.http import HttpResponse

        request.subscription = Subscription.objects.select_related("plan").get()
        if (request.method not in ("GET", "HEAD", "OPTIONS")
                and request.resolver_match.url_name not in ("logout", "subscription", "cafe_backup")
                and not (request.resolver_match.url_name == "api_access" and request.POST.get("action") == "revoke")
                and request.subscription.status == "expired"):
            return HttpResponse("Subscription expired. Read-only access. Ask the owner to renew.",
                                status=403)
