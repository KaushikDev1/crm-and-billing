import csv
from io import BytesIO, StringIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from apps.billing.history import safe_cell

NOTES = (
    "Amounts in INR by invoice date. Net is billed less refunds. Cancelled bills are excluded from billed sales.",
    "GST, discounts, payments and items are before refunds. Item totals exclude final rounding.",
    "Weekly labels show the Monday of the week. Only dates inside the selected range are counted.",
)


def amount(value):
    return f"{value:.2f}"


def metrics(sales):
    return [
        ("Net sales", amount(sales.net)), ("Bills issued", sales.issued),
        ("Average net bill", amount(sales.average)), ("GST invoiced", amount(sales.gst)),
        ("Billed sales", amount(sales.billed)), ("Discounts", amount(sales.discount)),
        ("Refunds", amount(sales.refunds)), ("Cancellations", sales.cancelled),
        ("Cancelled value", amount(sales.cancelled_amount)), ("Non-cancelled bills", sales.bills),
    ]


def sections(report):
    """One set of rows for the dashboard and both export formats."""
    for title, label, values in [
        ("Payment modes", "Mode", report.payments),
        ("Top selling items", "Item", report.items),
        ("Categories", "Category", report.categories),
    ]:
        payments = label == "Mode"
        ranked = sorted(values.items(), key=lambda pair: (
            -(pair[1].amount if payments else pair[1].units), -pair[1].amount, pair[0]
        ))
        yield title, [label, "Payments" if payments else "Units", "Amount"], [
            [name, value.units, amount(value.amount)] for name, value in ranked
        ]
    for title, label, values in [
        ("Sales by period", "Period", report.periods),
        ("Cashier sales", "Cashier", report.cashiers),
        ("Shift sales", "Shift · cashier", report.shifts),
    ]:
        headers = [label, "Issued", "Cancelled", "Billed", "Refunds", "Net", "Avg net", "GST", "Discounts"]
        yield title, headers, [
            [name, s.issued, s.cancelled, amount(s.billed), amount(s.refunds), amount(s.net),
             amount(s.average), amount(s.gst), amount(s.discount)] for name, s in values.items()
        ]


def csv_bytes(report, cafe):
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Cafe", safe_cell(cafe)])
    writer.writerow(["From", report.start, "Through", report.end, "Group", report.interval])
    writer.writerows(metrics(report.total))
    for title, headers, rows in sections(report):
        writer.writerow([])
        writer.writerow([title])
        writer.writerow(headers)
        for row in rows:
            writer.writerow([safe_cell(row[0]), *row[1:]])
    writer.writerows([[note] for note in NOTES])
    return buf.getvalue().encode("utf-8")


def pdf_bytes(report, cafe):
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title="Sales report",
                            leftMargin=36, rightMargin=36, topMargin=30, bottomMargin=30)
    green = colors.HexColor("#135643")
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=9, leading=12)
    heading = ParagraphStyle("heading", parent=body, fontSize=15, leading=20,
                             textColor=green, spaceAfter=6, keepWithNext=True)
    story = [Paragraph(escape(cafe) + " / Sales report", heading),
             Paragraph(f"{report.start} through {report.end} · Grouped by {report.interval}", body)]
    for note in NOTES:
        story.append(Paragraph(note, body))

    def table(headers, rows):
        data = [headers] + [[Paragraph(escape(str(cell)), body) for cell in row] for row in rows]
        widths = [180] + [570 / (len(headers) - 1)] * (len(headers) - 1)
        result = LongTable(data, colWidths=widths, repeatRows=1, splitInRow=1)
        result.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), green), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.whitesmoke, colors.white]),
            ("FONTSIZE", (0, 0), (-1, 0), 9), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        return result

    story.extend([Spacer(1, 12), table(["Metric", "Value"], metrics(report.total))])
    for title, headers, rows in sections(report):
        story.extend([Spacer(1, 12), Paragraph(title, heading)])
        story.append(table(headers, rows) if rows else Paragraph("No sales", body))
    doc.build(story)
    return buf.getvalue()
