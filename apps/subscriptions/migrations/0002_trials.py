from django.db import migrations


def provision(apps, schema_editor):
    plans = apps.get_model("subscriptions", "Plan").objects
    plans.create(name="Basic", price_inr=499, max_staff=5, max_bills=1000)
    plans.create(name="Pro", price_inr=999, max_staff=20, max_bills=5000)
    subscriptions = apps.get_model("subscriptions", "Subscription")
    subscriptions.objects.bulk_create(
        subscriptions(tenant_id=pk)
        for pk in apps.get_model("tenants", "Tenant").objects.values_list("pk", flat=True)
    )


class Migration(migrations.Migration):
    dependencies = [("subscriptions", "0001_initial")]
    operations = [migrations.RunPython(provision)]
