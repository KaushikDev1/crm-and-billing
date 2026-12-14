from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import CafeSettings, Shift


@never_cache
@require_safe
def workspace(request):
    shifts = Shift.objects.filter(user=request.user).order_by("-opened")
    return render(request, "tenants/workspace.html", {
        "profile": CafeSettings.objects.defer("logo_png").first(),
        "membership": request.member, "shifts": shifts[:10],
        "on_shift": shifts.filter(closed=None).exists(),
    })
