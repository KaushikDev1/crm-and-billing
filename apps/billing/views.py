from django import forms
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.menu.models import MenuItem
from apps.tenants.models import CafeSettings, Membership
from .services.catalog import Selection, quote_menu
from .services.pricing import Discount, ZERO


class DiscountForm(forms.Form):
    kind = forms.ChoiceField(choices=[("fixed", "₹ fixed"), ("percent", "%")],
                             initial="fixed", label="Discount type")
    amount = forms.DecimalField(max_digits=18, decimal_places=2, min_value=0,
                                required=False, label="Discount")

    def discount(self):
        return Discount(self.cleaned_data["amount"] or ZERO, self.cleaned_data["kind"])


class PreviewRow(DiscountForm):
    item = forms.TypedChoiceField(coerce=int)
    quantity = forms.IntegerField(min_value=1, max_value=999999, initial=1)

    def __init__(self, *args, choices, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item"].choices = choices
        self.order_fields(["item", "quantity", "kind", "amount"])


class BillForm(DiscountForm):
    supply = forms.ChoiceField(choices=[("intra", "Intra-state"), ("inter", "Inter-state")])
    rounding = forms.BooleanField(required=False, initial=True, label="Round to whole rupees")


PreviewRows = forms.formset_factory(PreviewRow, extra=2, min_num=1, validate_min=True,
                                    max_num=3, validate_max=True, absolute_max=3)


@never_cache
@require_http_methods(["GET", "POST"])
def preview(request):
    if request.member.role not in (Membership.Role.OWNER, Membership.Role.MANAGER):
        raise PermissionDenied
    choices = [("", "Select item")]
    for item in MenuItem.objects.filter(available=True, archived=False).defer("image_png"):
        choices.append((item.pk, f"{item.code} · {item.name} · ₹{item.price} · {item.gst_rate}%"))
    data = request.POST if request.method == "POST" else None
    rows = PreviewRows(data, form_kwargs={"choices": choices})
    bill = BillForm(data)
    quote = None
    if rows.is_valid() and bill.is_valid():
        selected = [Selection(row.cleaned_data["item"], row.cleaned_data["quantity"], row.discount())
                    for row in rows if row.cleaned_data]
        try:
            quote = quote_menu(selected, interstate=bill.cleaned_data["supply"] == "inter",
                               bill_discount=bill.discount(), round_rupees=bill.cleaned_data["rounding"])
        except ValueError as exc:
            bill.add_error(None, str(exc))
    return render(request, "billing/preview.html", {
        "rows": rows, "bill": bill, "quote": quote,
        "profile": CafeSettings.objects.defer("logo_png").first(),
    })
