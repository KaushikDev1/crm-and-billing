import json
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from django.core.signing import BadSignature
from django.db import IntegrityError
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_safe
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .services.history import STATUS, visible_bills, with_status
from .services.checkout import checkout


@never_cache
@require_POST
@sensitive_post_parameters("token", "payments")
def pay(request):
    try:
        payments = json.loads(request.POST.get("payments", ""))
        bill = checkout(request, request.POST.get("token", ""), payments)
    except BadSignature:
        return JsonResponse({"error": "Review expired or invalid. Please review again."}, status=400)
    except (ValueError, RecursionError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except IntegrityError:
        return JsonResponse({"error": "Duplicate payment reference or checkout conflict."}, status=409)
    return JsonResponse({"number": bill.number, "url": reverse("invoice", args=[request.tenant.slug, bill.pk])})


@never_cache
@require_safe
def invoice(request, pk):
    bill = get_object_or_404(with_status(visible_bills(request, receipt=True)), pk=pk)
    s = bill.snapshot
    tax = s["tax"]
    totals = [
        ("Subtotal", s["subtotal"]), ("Discount", s["discount"]),
        ("Service charge", tax["service_charge"]), ("Taxable value", tax["taxable"]),
        ("CGST", tax["cgst"]), ("SGST", tax["sgst"]), ("IGST", tax["igst"]),
        ("Total GST", s["gst"]), ("Round-off", s["rounding"]), ("Grand total", str(bill.total)),
    ]
    if bill.status != "paid":
        totals.extend([("Refunded", f"{bill.refunded:.2f}"), ("Net", f"{bill.remaining:.2f}")])
    payments = list(bill.payments.order_by("pk"))
    if request.GET.get("format") == "pdf":
        return FileResponse(invoice_pdf(bill, totals, payments), as_attachment=True,
                            filename=bill.number + ".pdf", content_type="application/pdf")
    width = request.GET.get("width", s["printer"])
    return render(request, "billing/invoice.html", dict(
        bill=bill, s=s, totals=totals, payments=payments, status=STATUS[bill.status],
        show_detail=request.member.role in ("owner", "manager") or bill.shift_id is not None, width="58" if width == "58" else "80",
    ))


pdfmetrics.registerFont(TTFont("Vera", str(Path(reportlab.__file__).parent / "fonts/Vera.ttf")))


def invoice_pdf(bill, totals, payments):
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, title=bill.number,
                            leftMargin=40, rightMargin=40, topMargin=42, bottomMargin=42)
    s = bill.snapshot
    ink = colors.HexColor("#135643")
    body = ParagraphStyle("body", fontName="Vera", fontSize=10, leading=15, spaceAfter=4)
    heading = ParagraphStyle("heading", parent=body, textColor=ink, fontSize=17, leading=22)

    def paragraph(value, style=body):
        return Paragraph(escape(str(value)), style)

    date = timezone.localtime(bill.issued).strftime("%d %b %Y %H:%M %Z")
    story = [paragraph(s["business"], heading), paragraph(s["address"]), paragraph(s["phone"])]
    for key in ("gstin", "fssai"):
        if s[key]:
            story.append(paragraph(f"{key.upper()} {s[key]}"))
    story.extend([Spacer(1, 12), paragraph(f"Invoice {bill.number}  /  {STATUS[bill.status].upper()}", heading),
                  paragraph(f"{date}   |   Cashier {s['cashier']}   |   {s['mode']} {s['table']}"),
                  paragraph(f"{s['customer']} {s['customer_phone']}"), Spacer(1, 12)])
    rows = [["Item", "Qty", "Rate", "GST", "Discount", "INR"]]
    for line in s["lines"]:
        title = " / ".join([line["name"], *line["options"]])
        if line["hsn"]:
            title += "  HSN " + line["hsn"]
        rows.append([paragraph(title), line["qty"], line["rate"], f"{line['gst']}%",
                     line["discount"], line["total"]])
    table = Table(rows, colWidths=[202, 47, 72, 40, 68, 85], repeatRows=1, splitInRow=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ink), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONT", (0, 0), (-1, -1), "Vera", 8), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.whitesmoke, colors.white]),
    ]))
    story.extend([table, Spacer(1, 12)])
    for label, amount in totals:
        story.append(paragraph(f"{label}   INR {amount}", heading if label == "Grand total" else body))
    for part in payments:
        story.append(paragraph(f"{part.mode.upper()}   INR {part.amount}   {part.reference}"))
        if part.mode == "cash":
            story.append(paragraph(f"Tendered {part.tendered}   Change {part.change}"))
    story.extend([Spacer(1, 12), paragraph(s["footer"])])
    doc.build(story)
    output.seek(0)
    return output
