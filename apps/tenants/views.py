from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import Membership


@never_cache
@require_safe
def workspace(request):
    membership = Membership.objects.select_related("tenant").get(user=request.user)
    return render(request, "tenants/workspace.html", {"membership": membership})
