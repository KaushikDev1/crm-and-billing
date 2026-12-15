import hashlib
import json
from dataclasses import asdict
from uuid import UUID, uuid4

from django.conf import settings
from django.core import signing
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from apps.menu.models import ItemOption, MenuItem
from apps.tenants.models import AuditEvent, CafeSettings, Membership, Shift, Tenant
from ..models import Bill, BillSequence, HeldOrder, Payment
from .cart import approval_needed, calculate_cart
from .tables import advance, assignment
from .payments import MockRazorpay, allocate

SALT = "billing.review.v1"


def digest(value):
    return hashlib.sha256(json.dumps(value, cls=DjangoJSONEncoder, sort_keys=True).encode()).hexdigest()


def authorize_review(request, cart, quote, held, approver, *, checkout_id=None):
    try:
        key = checkout_id
        if key is None:
            key = UUID(request.POST["checkout_id"]) if request.POST.get("checkout_id") else uuid4()
    except ValueError as exc:
        raise ValueError("Invalid checkout identifier.") from exc
    payload = dict(table_state=assignment(cart, held.pk if held else None),
                   key=str(key), user=request.user.pk, tenant=request.tenant.pk, cart=cart,
                   quote=digest(asdict(quote)), approver=approver,
                   hold=[held.pk, held.revision] if held else None)
    return signing.dumps(payload, salt=SALT, compress=True)


def snapshot(profile, cashier, cart, quote, items, options, approver):
    lines = []
    for row, priced in zip(cart["lines"], quote.lines, strict=True):
        item = items[row["id"]]
        names = [options[pk].name for pk in [row["variant"], *row["addons"]] if pk]
        lines.append(dict(
            id=item.pk, code=item.code, name=item.name, category=item.category.name,
            options=names, note=row["note"], hsn=item.hsn, qty=row["qty"],
            rate=priced.source.unit_price, gst=priced.rate, tax=asdict(priced.tax),
            discount=priced.item_discount + priced.bill_discount, total=priced.tax.total,
        ))
    data = dict(
        business=profile.business_name, address=profile.address, phone=profile.phone,
        gstin=profile.gstin, fssai=profile.fssai, footer=profile.footer, printer=profile.printer,
        cashier=cashier.username, customer=cart["name"], customer_phone=cart["phone"],
        mode=cart["mode"], table=cart["table"], inclusive=profile.inclusive,
        approver=approver, lines=lines, subtotal=quote.subtotal, discount=quote.discount,
        tax=asdict(quote.tax), gst=quote.tax.total_tax, rounding=quote.round_off,
    )
    return json.loads(json.dumps(data, cls=DjangoJSONEncoder))


@transaction.atomic
def checkout(request, token, payments, gateway=None):
    review = signing.loads(token, salt=SALT, max_age=600)
    if (review["user"], review["tenant"]) != (request.user.pk, request.tenant.pk):
        raise ValueError("This review belongs to another session.")
    # Serialize numbering and idempotency checks within one cafe on PostgreSQL.
    tenant = Tenant.objects.select_for_update().get(pk=request.tenant.pk)
    fingerprint = digest([review, payments])
    existing = Bill.objects.filter(checkout_id=review["key"]).first()
    if existing:
        if existing.fingerprint != fingerprint:
            raise ValueError("This order has already been paid with different details.")
        return existing

    state = assignment(review["cart"], review["hold"][0] if review["hold"] else None)
    if state != review.get("table_state"):
        raise ValueError("Table changed. Reload the floor plan before paying.")
    advance(state)
    if review["hold"]:
        pk, revision = review["hold"]
        deleted, _ = HeldOrder.objects.filter(pk=pk, revision=revision, user=request.user).delete()
        if not deleted:
            raise ValueError("Hold already processed or changed. Reload the POS.")

    profile = CafeSettings.objects.select_for_update().defer("logo_png").first()
    ids = [line["id"] for line in review["cart"]["lines"]]
    items = (MenuItem.objects.select_for_update().select_related("category")
             .defer("image_png").order_by("pk").in_bulk(ids))
    options = ItemOption.objects.select_for_update().filter(item_id__in=ids).order_by("pk").in_bulk()
    cart, quote = calculate_cart(review["cart"])
    if digest(asdict(quote)) != review["quote"]:
        raise ValueError("Prices changed. Review the order again.")
    if approval_needed(quote) and not Membership.objects.filter(
        user_id=review["approver"], is_active=True, user__is_active=True, role__in=["manager", "owner"]
    ).exists():
        raise ValueError("Discount approval expired. Review again.")

    now = timezone.now()
    from apps.subscriptions.services import check_capacity
    check_capacity("bill", now)
    year = timezone.localtime(now).year
    sequence, _ = BillSequence.objects.get_or_create(tenant=tenant, year=year)
    sequence.last += 1
    sequence.save(update_fields=["last"])
    bill = Bill.objects.create(
        number=f"CB-{year}-{sequence.last:04d}", checkout_id=review["key"],
        fingerprint=fingerprint, issued=now, cashier=request.user, total=quote.grand_total,
        shift=Shift.objects.filter(user=request.user, closed=None).first(),
        snapshot=snapshot(profile, request.user, cart, quote, items, options, review["approver"]),
    )
    if settings.PRODUCTION and gateway is None and isinstance(payments, list):
        if any(isinstance(p, dict) and p.get("mode") != "cash" for p in payments):
            raise ValueError("Only cash is available until a payment gateway is configured.")
    for part in allocate(quote.grand_total, payments, gateway or MockRazorpay()):
        Payment.objects.create(bill=bill, **part)
    AuditEvent.objects.create(action="bill.create", actor_id=request.user.pk, subject_id=bill.pk,
                              detail=f"{bill.number} · INR {bill.total:.2f}")
    return bill
