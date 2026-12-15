from django.conf import settings
from datetime import timedelta

from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import LoginWindow


def window_key(key):
    return salted_hmac("login-window", key, algorithm="sha256").hexdigest()


def reserve(key, limit):
    now = timezone.now()
    key = window_key(key)
    LoginWindow.objects.filter(expires__lte=now).delete()
    LoginWindow.objects.get_or_create(key=key, defaults={"expires": now + timedelta(minutes=5)})
    return LoginWindow.objects.filter(key=key, attempts__lt=limit).update(attempts=F("attempts") + 1)


class LoginThrottle:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code == 302 and hasattr(request, "login_key"):
            LoginWindow.objects.filter(key=window_key(request.login_key)).delete()
        return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        name = request.resolver_match.view_name
        if request.method != "POST" or name not in {"login", "admin:login", "password_reset"}:
            return
        identity = request.POST.get("username") or request.POST.get("email", "")
        key = "identity:" + identity.strip().casefold()
        ip = request.META["REMOTE_ADDR"]
        if settings.PRODUCTION:
            ip = request.META.get("HTTP_X_REAL_IP", ip)
        if not reserve("ip:" + ip, 60) or not reserve(key, 5):
            return HttpResponse("Too many attempts. Retry in five minutes.", status=429)
        if name != "password_reset":
            request.login_key = key
