"""Versioned starter menu shared with the Phase 4 opt-in migration."""
from django.apps import apps
from django.db import transaction


GROUPS = {
    "Coffee": [("Espresso", 90), ("Americano", 120), ("Latte", 150), ("Cappuccino", 160)],
    "Tea": [("Masala chai", 50), ("Green tea", 70), ("Lemon tea", 60), ("Iced tea", 110)],
    "Snacks": [("Fries", 100), ("Veg toast", 120), ("Chicken wrap", 210), ("Paneer roll", 170)],
    "Desserts": [("Brownie", 90), ("Muffin", 75), ("Cheesecake", 180), ("Fruit bowl", 110)],
    "Coolers": [("Lime soda", 80), ("Mango shake", 150), ("Cold coffee", 160), ("Lassi", 90)],
}


@transaction.atomic
def load_samples(tenant, registry=apps):
    marker = registry.get_model("menu", "SampleLoad")
    category = registry.get_model("menu", "Category")
    item = registry.get_model("menu", "MenuItem")
    option = registry.get_model("menu", "ItemOption")
    _, fresh = marker.objects.get_or_create(tenant=tenant)
    if not fresh:
        return
    for position, (name, items) in enumerate(GROUPS.items(), 1):
        group, _ = category.objects.get_or_create(
            tenant=tenant, name=name, defaults={"position": position}
        )
        for index, (label, price) in enumerate(items, 1):
            entry, created = item.objects.get_or_create(
                tenant=tenant, code=f"S{position}{index}",
                defaults=dict(name=label, category=group, price=price, gst_rate=5,
                              diet="non-veg" if label == "Chicken wrap" else "veg"),
            )
            if created and name == "Coffee":
                for kind, title, amount in [
                    ("variant", "Small", price), ("variant", "Medium", price + 25),
                    ("variant", "Large", price + 50), ("addon", "Extra shot", 30),
                ]:
                    option.objects.create(tenant=tenant, item=entry, kind=kind, name=title, price=amount)
