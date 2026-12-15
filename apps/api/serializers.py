from rest_framework import serializers as s

from apps.billing.models import Bill, Payment
from apps.menu.models import ItemOption, MenuItem


class Option(s.ModelSerializer):
    class Meta:
        model = ItemOption
        fields = ("id", "name", "kind", "price")


class Item(s.ModelSerializer):
    category = s.CharField(source="category.name")
    options = Option(many=True)

    class Meta:
        model = MenuItem
        fields = ("id", "code", "name", "category", "category_id", "price", "gst_rate",
                  "hsn", "diet", "description", "available", "options")


class ReceiptPayment(s.ModelSerializer):
    change = s.DecimalField(max_digits=22, decimal_places=2)

    class Meta:
        model = Payment
        fields = ("mode", "amount", "tendered", "change", "reference")


class Invoice(s.ModelSerializer):
    status = s.CharField()
    refunded = s.DecimalField(max_digits=22, decimal_places=2)
    remaining = s.DecimalField(max_digits=22, decimal_places=2)
    cashier = s.CharField(source="snapshot.cashier")

    class Meta:
        model = Bill
        fields = ("id", "number", "issued", "cashier", "total", "status", "refunded", "remaining")


class InvoiceDetail(Invoice):
    payments = ReceiptPayment(many=True)

    class Meta(Invoice.Meta):
        fields = Invoice.Meta.fields + ("snapshot", "payments")


class Line(s.Serializer):
    id = s.IntegerField(min_value=1, max_value=2**63-1)
    qty = s.IntegerField(min_value=1)
    variant = s.IntegerField(required=False, allow_null=True, min_value=1, max_value=2**63-1)
    addons = s.ListField(child=s.IntegerField(min_value=1, max_value=2**63-1), required=False, max_length=100)
    note = s.CharField(required=False, allow_blank=True, max_length=200)
    discount = s.CharField(required=False, max_length=22)
    kind = s.ChoiceField(["fixed", "percent"], required=False)


class Review(s.Serializer):
    checkout_id = s.UUIDField()
    mode = s.ChoiceField(["dine", "takeaway", "table"])
    lines = Line(many=True, allow_empty=False, max_length=100)
    table = s.CharField(required=False, max_length=30)
    name = s.CharField(required=False, max_length=100)
    phone = s.CharField(required=False, max_length=16)
    interstate = s.BooleanField(required=False)
    discount = s.CharField(required=False, max_length=22)
    kind = s.ChoiceField(["fixed", "percent"], required=False)


class Quote(s.Serializer):
    token = s.CharField()
    total = s.CharField()
    gst = s.CharField()
    discount = s.CharField()


class Tender(s.Serializer):
    mode = s.ChoiceField(["cash", "upi", "card"])
    amount = s.CharField(max_length=23)
    reference = s.CharField(required=False, max_length=64)


class Checkout(s.Serializer):
    token = s.CharField(trim_whitespace=False)
    payments = Tender(many=True, allow_empty=False, max_length=3)


class SalesResult(s.Serializer):
    start = s.DateField()
    end = s.DateField()
    interval = s.CharField()
    totals = s.DictField()
    breakdowns = s.DictField()
