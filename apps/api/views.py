from datetime import timedelta

from django.core import signing
from django.db import IntegrityError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.history import HistoryFilter
from apps.billing.services.cart import approval_needed, calculate_cart
from apps.billing.services.checkout import authorize_review, checkout
from apps.billing.services.history import APPROVERS, visible_bills, with_status
from apps.menu.models import MenuItem
from apps.reports.exports import metrics, sections
from apps.reports.sales import sales_report
from apps.reports.views import ReportForm
from apps.subscriptions.models import Subscription
from apps.tenants.context import tenant_scope
from apps.tenants.models import AuditEvent, Tenant
from .serializers import Checkout, Invoice, InvoiceDetail, Item, Quote, Review, SalesResult


class TokenSchema(OpenApiAuthenticationExtension):
    target_class = "apps.api.authentication.CafeToken"
    name = "CafeToken"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer"}


class Pages(PageNumberPagination):
    page_size = 25


class CafeView(APIView):
    def dispatch(self, request, cafe, **kwargs):
        self.cafe = cafe
        return super().dispatch(request, **kwargs)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        add_never_cache_headers(response)
        return response

    def initial(self, request, *args, **kwargs):
        # Use the middleware's ExitStack so tenant scope also covers rendering.
        request.tenant = get_object_or_404(Tenant, slug=self.cafe, is_active=True)
        request._tenant_stack.enter_context(tenant_scope(request.tenant))
        if kwargs.get("pk", 0) >= 2**63:
            raise NotFound()
        super().initial(request, *args, **kwargs)
        if request.method == "POST" and Subscription.objects.get().status == "expired":
            raise PermissionDenied("Subscription expired. Read-only access.")

    def page(self, rows, serializer):
        pages = Pages()
        return pages.get_paginated_response(serializer(pages.paginate_queryset(rows, self.request), many=True).data)


def params(*names):
    return [OpenApiParameter(name) for name in names]


def validated(form):
    if not form.is_valid():
        raise ValidationError(dict(form.errors))
    return form.cleaned_data


def menu(request):
    items = MenuItem.objects.filter(archived=False).select_related("category").prefetch_related("options").defer("image_png")
    return items if request.member.role in APPROVERS else items.filter(available=True)


class Menu(CafeView):
    pagination_class = Pages

    @extend_schema(parameters=params("q", "category", "available"), responses=Item(many=True))
    def get(self, request):
        """Search by name or code. Category takes a name, available takes true or false."""
        items = menu(request)
        q = request.GET.get("q", "")
        if q:
            items = items.filter(Q(name__icontains=q) | Q(code__icontains=q))
        if "category" in request.GET:
            items = items.filter(category__name__iexact=request.GET["category"])
        if "available" in request.GET:
            flag = request.GET["available"]
            if flag not in ("true", "false"):
                raise ValidationError("Use true or false for available.")
            items = items.filter(available=flag == "true")
        return self.page(items, Item)


class MenuDetail(CafeView):
    @extend_schema(responses=Item)
    def get(self, request, pk):
        return Response(Item(get_object_or_404(menu(request), pk=pk)).data)


class Bills(CafeView):
    pagination_class = Pages

    @extend_schema(parameters=params("q", "start", "end", "payment", "cashier", "status"),
                   responses=Invoice(many=True), operation_id="list_bills")
    def get(self, request):
        """Search bill history. Cashiers see only their own open shift."""
        bills = with_status(visible_bills(request))
        form = HistoryFilter(request.GET, bills)
        validated(form)
        return self.page(form.apply(bills).order_by("-issued", "-pk"), Invoice)

    @extend_schema(request=Checkout, responses=InvoiceDetail)
    def post(self, request):
        """Pay a reviewed order. Retry with the same token and payments."""
        data = Checkout(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            bill = checkout(request, **data.validated_data)
        except signing.BadSignature:
            raise ValidationError("Invalid or expired review.") from None
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except IntegrityError:
            return Response({"detail": "Duplicate payment or checkout."}, status=409)
        return receipt(request, bill.pk, direct=True)


def receipt(request, pk, direct=False):
    rows = with_status(visible_bills(request, receipt=direct))
    return Response(InvoiceDetail(get_object_or_404(rows, pk=pk)).data)


class BillDetail(CafeView):
    @extend_schema(responses=InvoiceDetail)
    def get(self, request, pk):
        return receipt(request, pk)


class ReviewBill(CafeView):
    @extend_schema(request=Review, responses=Quote)
    def post(self, request):
        """Review prices for a new checkout UUID. The signed quote lasts ten minutes."""
        data = Review(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            cart, quote = calculate_cart(data.validated_data)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        if approval_needed(quote):
            raise PermissionDenied("Complete this discount in POS with manager approval.")
        try:
            token = authorize_review(request, cart, quote, None, None,
                                     checkout_id=data.validated_data["checkout_id"])
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        if quote.discount:
            AuditEvent.objects.create(action="discount.review", detail=f"INR {quote.discount:.2f}", actor_id=request.user.pk)
        return Response(dict(token=token, total=str(quote.grand_total), gst=str(quote.tax.total_tax),
                             discount=str(quote.discount)))


class Sales(CafeView):
    @extend_schema(parameters=params("start", "end", "interval"), responses=SalesResult)
    def get(self, request):
        """Owner or manager sales in INR. Inclusive IST dates, interval day, week or month."""
        if request.member.role not in APPROVERS:
            raise PermissionDenied
        today = timezone.localdate()
        query = request.GET.copy()
        query.setdefault("start", today - timedelta(days=6))
        query.setdefault("end", today)
        query.setdefault("interval", "day")
        report = sales_report(**validated(ReportForm(query)))
        return Response(dict(start=report.start, end=report.end, interval=report.interval,
                             totals=dict(metrics(report.total)), breakdowns={
                                 title: [dict(zip(keys, row)) for row in rows]
                                 for title, keys, rows in sections(report)
                             }))
