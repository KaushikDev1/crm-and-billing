from django.db import migrations

from apps.menu.sample_v1 import load_samples


def populate(apps, schema_editor):
    profiles = apps.get_model("tenants", "CafeSettings").objects.filter(sample_menu=True)
    for profile in profiles.select_related("tenant").iterator():
        load_samples(profile.tenant, apps)


class Migration(migrations.Migration):
    dependencies = [("menu", "0001_initial")]
    operations = [migrations.RunPython(populate, migrations.RunPython.noop)]
