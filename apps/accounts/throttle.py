from datetime import timedelta

from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import LoginWindow


def reserve(key, limit):
    now = timezone.now()
    key = salted_hmac("login-window", key, algorithm="sha256").hexdigest()
    LoginWindow.objects.filter(expires__lte=now).delete()
    LoginWindow.objects.get_or_create(key=key, defaults={"expires": now + timedelta(minutes=5)})
    return LoginWindow.objects.filter(key=key, attempts__lt=limit).update(attempts=F("attempts") + 1)


class LoginThrottle:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        name = request.resolver_match.view_name
        if request.method != "POST" or name not in {"login", "admin:login", "password_reset"}:
            return
        identity = request.POST.get("username") or request.POST.get("email", "")
        key = "identity:" + identity.strip().casefold()
        if not reserve("ip:" + request.META["REMOTE_ADDR"], 60) or not reserve(key, 5):
            return HttpResponse("Too many attempts. Retry in five minutes.", status=429)
