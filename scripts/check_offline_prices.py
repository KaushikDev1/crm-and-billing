"""Run via python manage.py shell < scripts/check_offline_prices.py with Node.js available."""
import json
import subprocess
from decimal import Decimal
from itertools import product
from pathlib import Path

from apps.billing.offline import breakdown
from apps.billing.services.pricing import Discount, Line, calculate


def compare_prices():
    js = Path("templates/billing/local_price.js").read_text()
    cases = []
    for inclusive, interstate, enabled, service, rate, discount in product(
        (True, False), (True, False), (True, False), ("0", "3.75"), (0, 5, 12, 18), ("0", "5.25")
    ):
        lines = [Line(Decimal("79.99"), rate, 3, Discount(Decimal("1.01"))),
                 Line(Decimal("59.50"), 5, 2)]
        result = calculate(lines, inclusive=inclusive, interstate=interstate,
                           gst_enabled=enabled, service_percent=Decimal(service),
                           bill_discount=Discount(Decimal(discount), "percent"))
        profile = dict(inclusive=inclusive, gst=enabled, service=service, limit=10, until=9999999999)
        cart = dict(mode="dine", discount=discount, kind="percent", interstate=interstate, lines=[
            dict(id=1, qty=3, discount="1.01", addons=[]),
            dict(id=2, qty=2, variant=7, addons=[8]),
        ])
        cases.append([profile, cart, rate, breakdown(result)])

    js += """
const assert = require('node:assert/strict');
const cases = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
for (const [profile, cart, rate, expected] of cases) {
  const catalog = new Map([[1,{price:'79.99',gst:rate}],
    [2,{gst:5,options:[{id:7,price:'50.00'},{id:8,price:'9.50'}]}]]);
  assert.deepEqual(localQuote(cart, catalog, profile),expected);
}
"""
    subprocess.run(["node", "-e", js], input=json.dumps(cases), text=True, check=True)
    print(f"Matched {len(cases)} offline quotes with Django.")


compare_prices()
