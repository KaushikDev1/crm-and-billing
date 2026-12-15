from apps.subscriptions.services import check_capacity
from django.contrib.auth import login, logout
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_http_methods

from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, Membership, Shift, Tenant
from .forms import LoginForm, StaffForm


def record(action, actor=None, subject=None):
    AuditEvent.objects.create(action=action, actor_id=actor, subject_id=subject)


@never_cache
@sensitive_post_parameters("credential")
@require_http_methods(["GET", "POST"])
def sign_in(request):
    form = LoginForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        data = form.cleaned_data
        cafe = Tenant.objects.filter(slug=data["cafe"], is_active=True).first()
        if cafe:
            with tenant_scope(cafe):
                member = Membership.objects.select_related("user").filter(
                    user__username=data["username"], user__is_active=True, is_active=True
                ).first()
                pin = data["method"] == "pin"
                encoded = (member.pin_hash if pin else member.user.password) if member else ""
                if check_password(data["credential"], encoded) and member:
                    request.session.flush()
                    if pin:
                        # A local PIN must never establish global Django/admin credentials.
                        request.session["pin_member"] = member.pk
                        request.session["pin_stamp"] = member.pin_stamp()
                        request.session.set_expiry(8 * 3600)
                    else:
                        login(request, member.user)
                    record("login." + data["method"], member.user_id)
                    return redirect("workspace", cafe.slug)
                record("login.failed")
        else:
            make_password(data["credential"])
        form.add_error(None, "Check the cafe, username and credentials.")
    return render(request, "accounts/form.html", {"form": form, "title": "Sign in"})


@require_POST
def sign_out(request):
    record("logout", request.user.pk)
    logout(request)
    return redirect("login")


@never_cache
@sensitive_post_parameters("pin", "password1", "password2")
@require_http_methods(["GET", "POST"])
def staff(request):
    roles = request.member.assignable_roles
    if not roles:
        raise PermissionDenied
    form = StaffForm(roles, request.POST if request.method == "POST" else None)
    if form.is_valid():
        try:
            with transaction.atomic():
                check_capacity("staff")
                user = form.save()
                member = Membership.objects.create(
                    user=user, role=form.cleaned_data["role"],
                    pin_hash=make_password(form.cleaned_data["pin"]),
                )
                record("staff.add." + member.role, request.user.pk, user.pk)
        except ValueError as exc:
            form.add_error(None, str(exc))
        except IntegrityError:
            form.add_error(None, "Could not create this account.")
        else:
            return redirect("staff", request.tenant.slug)
    members = Membership.objects.filter(role__in=roles).select_related("user").order_by("user__username")
    return render(request, "accounts/staff.html", {"form": form, "members": members})


@require_POST
@transaction.atomic
def change_staff(request, pk):
    if request.member.role != Membership.Role.OWNER:
        raise PermissionDenied
    Tenant.objects.select_for_update().get(pk=request.tenant.pk)
    member = get_object_or_404(Membership.objects.select_for_update(), pk=pk,
                               role__in=request.member.assignable_roles)
    action = request.POST.get("action")
    if action in request.member.assignable_roles:
        member.role = action
    elif action in ("enable", "disable"):
        if action == "enable" and not member.is_active:
            try:
                check_capacity("staff")
            except ValueError as exc:
                return HttpResponse(str(exc), status=409)
        member.is_active = action == "enable"
    else:
        return HttpResponse(status=400)
    if not member.is_active or member.role != Membership.Role.CASHIER:
        Shift.objects.filter(user=member.user, closed=None).update(closed=timezone.now())
    member.save()
    record("staff." + action, request.user.pk, member.user_id)
    return redirect("staff", request.tenant.slug)


@require_POST
@transaction.atomic
def shift(request, action):
    member = Membership.objects.select_for_update().get(pk=request.member.pk)
    if member.role != Membership.Role.CASHIER or not member.is_active:
        raise PermissionDenied
    if action == "open":
        _, changed = Shift.objects.get_or_create(user=request.user, closed=None)
    elif action == "close":
        changed = Shift.objects.filter(user=request.user, closed=None).update(closed=timezone.now())
    else:
        return HttpResponse(status=400)
    if not changed:
        return HttpResponse("Shift state already changed.", status=409)
    record("shift." + action, request.user.pk)
    return redirect("workspace", request.tenant.slug)
