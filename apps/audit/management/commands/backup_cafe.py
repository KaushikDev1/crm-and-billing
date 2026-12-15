import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.audit.backup import snapshot
from apps.tenants.context import tenant_scope
from apps.tenants.models import Tenant


class Command(BaseCommand):
    help = "Create a private business data archive for one cafe."

    def add_arguments(self, parser):
        parser.add_argument("slug")
        parser.add_argument("output", type=Path)

    def handle(self, slug, output, **options):
        try:
            cafe = Tenant.objects.get(slug=slug)
        except Tenant.DoesNotExist as exc:
            raise CommandError("Unknown cafe.") from exc
        try:
            fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except OSError as exc:
            raise CommandError(str(exc)) from exc
        try:
            with os.fdopen(fd, "wb") as stream, tenant_scope(cafe):
                snapshot(cafe, stream)
        except Exception:
            output.unlink(missing_ok=True)
            raise
        self.stdout.write(f"Saved {slug} to {output}")
