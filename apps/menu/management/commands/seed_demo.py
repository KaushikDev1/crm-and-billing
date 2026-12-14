import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.tenants.context import tenant_scope
from apps.tenants.models import CafeSettings, Membership, Tenant
from apps.menu.sample_v1 import load_samples


class Command(BaseCommand):
    help = "Create a local demo cafe and three password logins."

    @transaction.atomic
    def handle(self, *args, **options):
        password = os.environ.get("DEMO_PASSWORD")
        if not password:
            raise CommandError("Set DEMO_PASSWORD for demo logins.")
        try:
            validate_password(password)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        cafe, created = Tenant.objects.get_or_create(slug="demo", defaults={"name": "Demo Cafe"})
        with tenant_scope(cafe):
            if not created:
                for role in Membership.Role.values:
                    if not Membership.objects.filter(role=role, user__username=f"demo-{role}").exists():
                        raise CommandError("Existing demo slug belongs to another workspace.")
                self.stdout.write("Demo already exists. No changes.")
                return
            for role in Membership.Role.values:
                username = f"demo-{role}"
                if User.objects.filter(username=username).exists():
                    raise CommandError(f"Username {username} already exists.")
                user = User.objects.create_user(username, password=password)
                Membership.objects.create(user=user, role=role)
            CafeSettings.objects.create(business_name=cafe.name, phone="0000000000",
                                        address="Demo Street", complete=True, sample_menu=True)
            load_samples(cafe)
        self.stdout.write("Created demo cafe with 20 items. See README for usernames.")
