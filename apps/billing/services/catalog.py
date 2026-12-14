"""Resolve current-cafe catalog inputs before invoking the pricing engine."""
from dataclasses import dataclass

from apps.menu.models import ItemOption, MenuItem
from apps.tenants.models import CafeSettings
from .pricing import Discount, Line, calculate


@dataclass(frozen=True)
class Selection:
    item_id: int
    quantity: int = 1
    discount: Discount = Discount()
    variant_id: int | None = None
    addon_ids: tuple[int, ...] = ()


def quote_menu(selections, *, interstate, bill_discount=Discount(), round_rupees=True):
    settings = CafeSettings.objects.defer("logo_png").first()
    if not settings:
        raise ValueError("Save cafe settings before calculating prices.")
    selections = tuple(selections)
    ids = set()
    for choice in selections:
        keys = [choice.item_id, *choice.addon_ids]
        if choice.variant_id is not None:
            keys.append(choice.variant_id)
        if any(type(key) is not int or not 0 < key < 2**63 for key in keys):
            raise ValueError("Invalid menu identifier.")
        if len(set(choice.addon_ids)) != len(choice.addon_ids):
            raise ValueError("Choose each add-on only once.")
        ids.add(choice.item_id)

    items = MenuItem.objects.filter(available=True, archived=False).defer("image_png").in_bulk(ids)
    options = {(opt.item_id, opt.kind, opt.pk): opt.price
               for opt in ItemOption.objects.filter(item_id__in=ids)}
    lines = []
    for choice in selections:
        try:
            item = items[choice.item_id]
            price = item.price
            if choice.variant_id is not None:
                price = options[item.pk, "variant", choice.variant_id]
            for pk in choice.addon_ids:
                price += options[item.pk, "addon", pk]
        except KeyError as exc:
            raise ValueError("An item or option is unavailable.") from exc
        lines.append(Line(price, item.gst_rate, choice.quantity, choice.discount))
    return calculate(lines, inclusive=settings.inclusive, gst_enabled=settings.gst_enabled,
                     interstate=interstate, service_percent=settings.service_charge,
                     bill_discount=bill_discount, round_rupees=round_rupees)
