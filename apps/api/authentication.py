import hashlib

from django.utils import timezone
from django.utils.crypto import constant_time_compare
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import AccessToken


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class CafeToken(BaseAuthentication):
    def authenticate_header(self, request):
        return "Bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if len(parts) != 2 or parts[0].lower() != b"bearer":
            return None
        token = AccessToken.objects.select_related("member__user").filter(
            digest=digest(parts[1]), expires__gt=timezone.now(), member__tenant=request.tenant,
            member__is_active=True, member__user__is_active=True,
        ).first()
        if not token or not constant_time_compare(token.member.pin_stamp(), token.stamp):
            raise AuthenticationFailed("Invalid or expired token.")
        request.member = token.member
        return token.member.user, token
