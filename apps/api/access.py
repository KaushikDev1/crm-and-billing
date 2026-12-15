import secrets
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.tenants.models import AuditEvent
from .authentication import digest
from .models import AccessToken


@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def access(request):
    if request.session.get("pin_member"):
        raise PermissionDenied
    member = request.member
    raw = None
    tokens = AccessToken.objects.filter(member=member)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "revoke":
            tokens.delete()
            AuditEvent.objects.create(action="api.revoke", actor_id=request.user.pk)
            return redirect("api_access", request.tenant.slug)
        if action != "issue":
            return HttpResponseBadRequest("Choose issue or revoke.")
        raw = secrets.token_urlsafe(32)
        AccessToken.objects.update_or_create(member=member, defaults={
            "digest": digest(raw.encode()), "stamp": member.pin_stamp(),
            "expires": timezone.now() + timedelta(hours=8),
        })
        AuditEvent.objects.create(action="api.issue", actor_id=request.user.pk)
    return render(request, "api/access.html", {
        "raw": raw, "token": tokens.filter(expires__gt=timezone.now(), stamp=member.pin_stamp()).first(),
    })
