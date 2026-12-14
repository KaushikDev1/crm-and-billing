from django.contrib.auth import login
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from apps.menu.sample_v1 import load_samples
from .context import tenant_scope
from .forms import BillingForm, ProfileForm, SignupForm
from .models import AuditEvent, CafeSettings, Membership, Tenant


@never_cache
@sensitive_post_parameters("password1", "password2")
@require_http_methods(["GET", "POST"])
def signup(request):
    form = SignupForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                user = form.save()
                cafe = Tenant.objects.create(name=data["cafe"], slug=form.slug)
                with tenant_scope(cafe):
                    Membership.objects.create(user=user, role=Membership.Role.OWNER)
                    CafeSettings.objects.create(business_name=cafe.name, phone=data["phone"])
                    AuditEvent.objects.create(action="cafe.signup", actor_id=user.pk)
        except (IntegrityError, ValidationError):
            form.add_error(None, "Could not register this cafe. Check the cafe name and email.")
        else:
            request.session.flush()
            login(request, user)
            return redirect("setup", cafe.slug, "profile")
    return render(request, "tenants/setup.html", {"form": form, "step": 1})


@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def setup(request, step):
    if request.member.role != Membership.Role.OWNER:
        raise PermissionDenied
    if step not in ("profile", "billing"):
        raise Http404
    cafe = request.tenant
    profile = CafeSettings.objects.select_for_update().filter(tenant=cafe).first()
    if profile is None:
        profile = CafeSettings(tenant=cafe, business_name=cafe.name)
    billing = step == "billing"
    if billing and not profile.address:
        return redirect("setup", cafe.slug, "profile")
    form_class = BillingForm if billing else ProfileForm
    form = form_class(request.POST if request.method == "POST" else None,
                      request.FILES or None, instance=profile)
    if form.is_valid():
        if billing:
            profile.complete = True
        elif form.cleaned_data["remove_logo"]:
            profile.logo_png = b""
        elif form.cleaned_data["logo"]:
            profile.logo_png = form.cleaned_data["logo"]
        form.save()
        if billing and profile.sample_menu:
            load_samples(cafe)
        AuditEvent.objects.create(action="setup." + step, actor_id=request.user.pk)
        if billing:
            return redirect("workspace", cafe.slug)
        return redirect("setup", cafe.slug, "billing")
    return render(request, "tenants/setup.html", {
        "form": form, "step": 3 if billing else 2, "profile": profile,
    })


@never_cache
@require_safe
def logo(request):
    profile = get_object_or_404(CafeSettings, tenant=request.tenant)
    if not profile.logo_png:
        raise Http404
    return HttpResponse(bytes(profile.logo_png), content_type="image/png")
