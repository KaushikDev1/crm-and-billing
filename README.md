# Cafe POS • Phase 16

Cafe owners can register and configure their own workspace. Menu management and
demo accounts are available. POS supports local payments and invoices with simulated digital verification. Use development data only in the local stack. See [Phase 16](#phase-16--release-checklist) for the separate HTTPS stack and launch limitations.

## Owner onboarding

After local setup, open /signup/ or choose Register cafe. Enter a unique
cafe name containing Latin letters or digits, owner name, email, phone
and password. Registration creates the cafe, owner and profile in one
transaction. Save the generated cafe slug displayed on the next screen.
Use the slug, lowercase email and password at /login/ to return.

- Business details require an address, phone and business name. The optional
  FSSAI number takes 14 digits. GSTIN validation checks format, state code
  and checksum locally. It does not verify registration with a government service.
- An optional PNG or JPEG up to 2 MB and four megapixels is resized to fit
  512 × 512 and stored as a PNG in the database. Only active members of that
  cafe can fetch /t/<slug>/logo/.
- Choose GST on or off, a default slab (0, 5, 12 or 18 percent), inclusive
  or exclusive pricing, service charge (0–100 percent), receipt type
  (58 mm, 80 mm or A4) and footer. Enable GST only after saving a GSTIN.
  Selecting the sample menu loads 20 starter items once. Existing opt-ins are
  processed on migration. Existing codes and edited prices are preserved.
- Reopen Finish setup or Cafe settings from the workspace to resume or edit.
  Only owners may change settings. Saved preferences will be used by future
  menu, tax and invoice modules.

See apps/tenants/forms.py and onboarding.py for validation and request handling.
Run the full suite below including tests/test_onboarding.py.

## Local setup (Python 3.12, SQLite)

From the repository root on Linux or macOS, run the following once.
The environment file creation refuses to overwrite an existing file.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
umask 077
python - <<'PY'
from pathlib import Path
import secrets
with open(".env", "x") as output:
    template = Path(".env.example").read_text()
    output.write(template.replace("SECRET_KEY=", "SECRET_KEY="+secrets.token_hex(40))
                 .replace("POSTGRES_PASSWORD=", "POSTGRES_PASSWORD="+secrets.token_hex(24)))
PY
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8010
```

For later sessions activate the virtual environment, migrate and run the server.
Open http://127.0.0.1:8010/ and use /admin/ with your own superuser.
WhiteNoise serves the bundled Bootstrap CSS and Chart.js files. GET /health/ runs SELECT 1 and returns
HTTP 200 with {"status":"ok"} or 503 on a database error.

## PostgreSQL via Docker Compose

Create .env as above and stop any local server using port 8010.
Run `docker compose up --build -d`. The web container waits for PostgreSQL,
applies migrations and serves the same address. Run
`docker compose exec web python manage.py createsuperuser` for this database.
Rebuild after source changes. Use `docker compose logs web` for startup errors
and `docker compose down` to stop while keeping the pgdata volume.

On a cloud host with a private TLS issuer, build with the trusted system
bundle mounted only during installation, then start the local image.

```sh
docker build --secret id=ca,src=/etc/ssl/certs/ca-certificates.crt -t crm-and-billing-web .
docker compose up -d --no-build
```

## Configuration

Keep .env private. SECRET_KEY signs Django data. DEBUG enables local debugging
and development static assets. ALLOWED_HOSTS is a comma-separated host list.
DATABASE_URL selects SQLite locally or a PostgreSQL URL for an existing server.
Compose sets USE_POSTGRES=true to use db, database and user pos, and
POSTGRES_PASSWORD from .env. Keep that password stable across volume reuse.
These settings and the Django development server are for local use only.

## Verification

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --check
python -m pytest -q
docker compose config -q
docker compose exec -T web python -m pytest -q
```

pytest creates an isolated test database. External PostgreSQL test users need
database creation permission. Coverage below 80% fails the suite.

## Layout

- config/ holds settings, URL routing, ASGI and WSGI entry points.
- apps/accounts/ defines the custom user, admin registration and migrations.
- apps/core/ contains database health checks.
- apps/reports/ calculates sales and creates CSV and PDF reports, including queued PDFs.
- apps/subscriptions/ manages tenant trials, quotas and simulated plan payments.
- apps/api/ contains DRF endpoints, token authentication and serializers.
- apps/audit/ provides the owner activity log, CSV export and per-cafe business archive.
- templates/ contains the Bootstrap base and landing page.
- tests/ exercises the foundation on either database.

## Cafe workspaces

Apply migrations with `python manage.py migrate`. For Compose, rebuild and
start the web service as above. For optional manual provisioning instead of signup,
create a local superuser, then run `python manage.py shell` (or
`docker compose exec web python manage.py shell` in Compose) and enter:

```python
from django.contrib.auth import get_user_model
from apps.tenants.context import tenant_scope
from apps.tenants.models import Tenant, Membership

user = get_user_model().objects.get(username=input("Local admin username: "))
cafe, _ = Tenant.objects.get_or_create(slug="coffee-house", defaults={"name": "Coffee House"})
with tenant_scope(cafe):
    Membership.objects.update_or_create(user=user, defaults={"role": "owner"})
```

Sign in at /admin/ and visit /t/coffee-house/ in the same browser. Even
superusers need membership. Anonymous, inactive and unrelated accounts get
404, as do unknown or disabled cafes. A user can belong to multiple cafes
with one membership per cafe. Use lowercase alphanumeric slug segments
separated by single hyphens.

### Developer isolation rules

- apps/tenants/ owns the global cafe directory, memberships and request scope.
  Use the tenant_slug URL parameter for all cafe views. Middleware checks
  membership after Django authentication and sets request.tenant.
- Inherit TenantRecord for cafe data. Its objects manager filters by the
  current cafe. Missing scope yields no records and rejects object creation.
  Use tenant_scope only from trusted scripts after verifying the target.
- Keep evaluated objects and cached query results within the same request.
  Django platform users and Tenant are global. The isolation layer operates
  in the application. Raw SQL, Django internal base managers and unscoped
  joins from global models can bypass it. Never expose those to cafe views.
  No database row-level security policies are configured.
- Run the full suite as above or select the tenant cases with
  `python -m pytest tests/test_tenants.py`.

## Staff access and shifts

Run migrations first. Existing memberships default to cashier. New registrations
receive owner access automatically. The optional manual example promotes
a trusted administrator in coffee-house.

1. Visit /login/ and enter the cafe slug, username and password.
2. Owners can create managers and cashiers, change those roles and disable
   or re-enable memberships. Managers can list and add cashiers only.
   Staff creation uses a new platform username, email, password and a six-digit
   cafe PIN. Use a separate email controlled by the staff member.
3. Sign out and choose Tablet PIN on /login/ with the new username and cafe.
   A PIN session expires after eight hours and applies only to that membership.
   Password reset invalidates existing sessions but does not change the PIN.
4. Cashiers can open or close their own shift and see their ten most recent
   shifts. Signing out leaves the shift open. Disabling or promoting a cashier
   closes any open shift. Sales will be attached when billing is implemented.

The application records tenant-scoped sign-in outcomes for known active cafes,
sign-outs, staff changes and shift transitions in AuditEvent. Owners can view the audit dashboard
from the workspace. Login windows are database-backed and shared across
workers. Five failed attempts per username or 60 submissions per source IP in
five minutes trigger a 429 on the next attempt. Configure the web server to
provide a reliable REMOTE_ADDR behind proxies.

Use /reset/ for email recovery. The default console backend prints private reset
links to the local server console. For real delivery set EMAIL_BACKEND to
django.core.mail.backends.smtp.EmailBackend and configure EMAIL_HOST,
EMAIL_PORT, EMAIL_USE_TLS, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD and
DEFAULT_FROM_EMAIL in the private environment. Keep DEBUG off outside local
development. Tests use Django's in-memory mailbox.

Run the full verification commands above. tests/test_staff.py covers staff
and recovery. apps/accounts/ contains forms, views and login throttling.

## Menu management

Run migrations before opening **Manage menu** in the workspace. Owners and
managers can use /t/<slug>/menu/. Cashiers have no menu administration access.
Create a category first. Click its name to edit its position (lowest first)
or delete it when unused. Click an item name to edit it or expand Archive
item to confirm removal. Archived records retain their codes and category
references. Pause and resume availability without archiving.

Item codes are uppercased and unique per cafe. Price is in rupees with up
to two decimal places. HSN accepts 4, 6 or 8 digits. Photos follow the same
private storage and size rules as cafe logos. Choose **Variant or add-on**
on an item card to set full variant prices or extra charges. Click an
option name to edit or remove it.

### CSV workflows

- **Import CSV** offers a sample with the exact header
  `category,code,name,price,gst_rate,diet,hsn,description`. Use new codes,
  a numeric GST rate (0, 5, 12 or 18) and veg or non-veg. HSN and description
  may be empty. Missing categories are created. New items are available.
- **Bulk prices** downloads a `code,price` file for non-archived items.
  Keep only rows to update and upload the edited file. This changes base
  prices and records audit events. Option prices are edited separately.
- Both imports require UTF-8 with headers, up to 500 rows and 1 MB. A single
  invalid row cancels the entire import. Correct the error and resubmit.

### Local demo

Run only in a development database. Choose a strong temporary password
when prompted. The management command reads DEMO_PASSWORD from the process
environment and does not print or store a plaintext password.

```bash
read -rsp 'Local demo password: ' DEMO_PASSWORD
export DEMO_PASSWORD
python manage.py seed_demo
unset DEMO_PASSWORD
```

For Compose, replace the Python command above with
`docker compose exec -T -e DEMO_PASSWORD web python manage.py seed_demo`.
Use cafe slug **demo**, username **demo-owner**, **demo-manager** or
**demo-cashier**, password mode and the chosen password at /login/.
The seed creates five categories, 20 items, coffee sizes and extra shots.
Repeating the command leaves existing demo data and passwords unchanged.

Menu code lives in apps/menu/ and templates/menu/. Run the full verification
suite above, including tests/test_menu.py and tests/test_onboarding.py.

## Phase 6 • GST and pricing

Sign in as an owner or manager and open **Check pricing** in the workspace
(`/t/<slug>/pricing/`). Select one to three available base items. Enter
quantities, optional line and bill discounts, and the supply type. Expand
a result to inspect the per-item split. This calculator creates no orders,
invoices or payments. It uses the existing menu and cafe settings tables.
No new migration is needed. Demo GST is off until enabled in cafe settings.

### Calculation policy

- The public service in `apps/billing/services/catalog.py` resolves current
  tenant prices from item and option IDs. A variant replaces the base price.
  Each selected add-on applies once per unit. The calculator UI previews
  base prices only. The service accepts variants and add-ons for later POS use.
- `pricing.calculate` accepts Decimal rupees and percentages with at most two
  decimal places, integer quantities from 1 to 999999 and rates 0, 5, 12 or 18.
  Pass explicit inclusive and interstate flags. Supply type is caller-selected.
  GST disabled treats listed amounts as final before service charge.
- Apply item discounts to quantity times unit price. Fixed item discounts
  apply once per line. Apply bill discount to the remaining subtotal.
  Distribute it by remaining line value, assigning leftover paise to the
  largest fractional remainders in stable input order. Reject over-discounting.
- `tax.line_tax` extracts included GST as amount × rate / (100 + rate).
  Service charge is computed per line on the discounted pre-tax base and is
  included in taxable value at that item's rate. For inclusive prices retain
  embedded tax and add GST on the charge. For exclusive prices calculate GST
  on the combined taxable value.
- Round monetary calculations half-up to paise. Split intra-state GST into
  CGST and SGST, assigning any odd paisa to CGST. Inter-state uses IGST.
  Round the final sum once to whole rupees by default. The signed adjustment
  is separate. Set round_rupees=False for exact paise totals.
- Example with two ₹90 items at 5% exclusive, ₹10 line discount and 10%
  bill discount gives ₹153 before service. A 10% service charge adds ₹15.30,
  GST adds ₹8.42 and rounding adds ₹0.28 for ₹177 payable.

Run the full verification suite above. For focused checks use
`python -m pytest tests/test_pricing.py tests/test_billing_preview.py --no-cov`.
Confirm tax and service-charge policy with your accountant before live use.

## Phase 7 • POS

Apply `python manage.py migrate` to create the held-order table. In the cafe
workspace choose **Open POS** as owner, manager or cashier. The route is
`/t/<slug>/pos/`. Save cafe settings and add available menu items first.

- Search by name or code, or choose a category. Items with options open a
  variant and add-on picker. Click a cart line's name to edit options, note
  or discount. Use the quantity buttons or Remove to adjust the cart.
- Choose dine-in, takeaway or a table label. Customer name and phone are
  optional. Check Inter-state for IGST. Item and bill discounts accept INR
  or percent. Prices, availability, option ownership and taxes are recalculated
  on the server. Amounts on the cards are base prices. Cart line totals include
  allocated discounts, service and GST before whole-bill rounding.
- **Hold** persists a draft. **Held** lists only the current user's drafts
  in this cafe. Resume reopens a copy and recalculates current prices. Hold
  again to update that draft. A stale revision cannot overwrite newer edits.
  Discard removes a saved draft. Unheld edits are lost on page refresh.
- **F2** starts a new cart. **F4** opens review and payment. Review does not take a
  payment, issue an invoice or remove a hold. See Phase 14 for table
  assignment and occupancy rules.
- Set POS_DISCOUNT_LIMIT in the environment (default 10, integer 0–100).
  If combined discounts exceed this percentage on any line, hold and review
  each require a fresh active manager or owner username and six-digit PIN
  from the same cafe. Failed attempts are rate limited. To test with the
  password-only demo accounts, sign in as demo-owner and create a manager
  with a PIN via Manage staff. Use test data only. PINs are never saved
  in held orders. Audit events record discount actions and approving user IDs.

The request handlers live in apps/billing/pos.py, cart validation in
apps/billing/services/cart.py and the client in templates/billing/pos.*.
Run the full suite above or `python -m pytest tests/test_pos.py --no-cov`.

## Phase 8 • Checkout and receipts

Reinstall requirements (ReportLab is new) and run `python manage.py migrate`.
Rebuild the Compose web image if using Docker.

1. In Open POS add items, then press F4 or Pay. Enter approval if prompted.
   Review uses current prices and provides a signed checkout token valid for
   ten minutes. Review again if it expires or pricing changes.
2. Cash defaults to the exact total. For UPI or card, clear cash and enter the
   amount and transaction ID. For a split, enter each mode once. Only cash
   can include change. For a ₹189 bill, enter ₹100 received in cash plus
   ₹100 UPI. The receipt applies ₹89 cash and shows ₹11 change. For a free
   order leave the cash field at zero.
3. Confirm payment once. Retry with the same details on a network interruption.
   The same checkout key and reviewed inputs return the original invoice.
   Changing payment details after success is rejected. Each transaction ID
   must be unique within its cafe and payment mode. Never enter card numbers,
   bank PINs or other payment credentials.
4. Select 58 mm or 80 mm and Print using the matching printer roll setting
   with browser headers off. For A4 use Download A4 PDF. The thermal layout
   uses browser printing. No direct USB or ESC/POS device driver is included.

**Mock payments only.** The Razorpay adapter in apps/billing/services/payments.py
simulates digital confirmation locally. References beginning with FAIL- simulate
a decline. No gateway calls, funds transfers or reconciliation occur. Paid
status represents the local record. Use test data only.

Checkout locks the cafe row on PostgreSQL and assigns CB-YYYY-NNNN numbers
per cafe and local calendar year. It atomically saves the cashier, open shift
if present, immutable invoice snapshot, tenders and audit event, and consumes
the hold. A failed checkout rolls these changes back. The application rejects
edits and deletes of finalized bills and payments through its public ORM.
Cashiers can reprint their open shift receipts. Owners and managers can access their
cafe's receipts. A4 output uses the bundled Vera font and INR labels. Verify
font coverage for non-Latin business and item names before deployment.

Run the full suite on both databases. The parallel checkout test in
tests/test_checkout.py requires PostgreSQL because SQLite lacks row locks.

## Phase 9 • Bill history and approvals

Apply `python manage.py migrate` and restart the web process. Rebuild the web
image for Compose. From the workspace or receipt, open **Bill history**
(`/t/<slug>/bills/`). Use the bill number link to inspect the original sale,
payment breakdown, adjustments, receipt and A4 PDF.

- Owners and managers can view their cafe's history and export every matching
  bill to CSV. Cashiers see only their own open shift in history. Checkout
  without a shift still provides a direct receipt, but the sale only appears
  in management history. Closed shift receipts require management access.
- Search by bill number or customer phone. Filters combine by issue date,
  cashier, payment mode and current status. Both dates include the whole
  local day (Asia/Kolkata). Split payments match each included mode as well
  as Split. History shows 20 bills per page, newest first. Export uses the
  applied filters across all pages. CSV text that could be interpreted as a
  spreadsheet formula is prefixed with an apostrophe.
- An active manager or owner signs in, opens the bill and approves the
  action with the confirmation checkbox and submit button. Cancellation
  requires a reason and is available only before any refund. A cancellation
  reduces the recorded net sale to zero and prevents further adjustments.
- Use **Record refund** to enter a positive rupee amount with up to two
  decimal places. The default is the full remaining balance. A note is
  optional. Partial refunds can continue up to the original total. Reload
  before approving again if another user has changed the bill.
- Adjustments are permanent local records. Approval does not transfer money,
  reverse a payment at a gateway or create a tax credit note. Reprints show
  current status and net amount alongside the original sale. The original
  bill and payment rows remain unchanged.

Approval records retain actor, timestamp, amount and reason. Each successful
approval writes an audit event in the same transaction. The service locks
the bill on PostgreSQL and rejects stale revisions, including duplicate
submissions. See apps/billing/services/history.py and tests/test_history.py.
Use the full verification commands above to include PostgreSQL concurrency
tests. SQLite skips the PostgreSQL row-locking checks.

## Sales dashboard and reports

Owners and managers can open **Sales dashboard** in the cafe workspace
at `/t/<slug>/reports/`. Cashiers retain their own shift view in bill history.
Choose today, this week, this month, the last 7 or 30 days, or a custom
inclusive range. Select daily, weekly or monthly grouping and apply the dates
before downloading a CSV or A4 PDF. The default is seven days including today.
The charts compare billed and net sales and show payments by mode. The tables
and direct downloads also work without JavaScript or a running worker.

- Dates use the invoice's issue time in Asia/Kolkata. Weeks begin on Monday.
  Only days within the range count. Ranges spanning more than 730 days omit
  periods with no invoices.
- Issued count includes cancellations. Billed sales exclude cancellations.
  Net sales subtract refunds from billed sales. Average net bill divides
  net sales by the number of non-cancelled bills, including fully refunded
  bills. A later refund changes the original invoice date's report.
- GST, discounts, payment amounts, units and item and category totals exclude
  cancellations and show original values before refunds. The refund ledger
  records a bill amount without allocating it to items, GST or payment modes.
  A split bill contributes each payment separately. Item totals include line
  taxes and discounts before final bill rounding. Items rank by units sold.
- Cashier and shift totals use the cashier recorded at checkout. Sales
  without a shift appear under **No shift** for that cashier.

### Background PDFs and email

Compose starts Redis and a Celery worker alongside PostgreSQL and the web
service. Run `docker compose exec worker celery -A config inspect ping`
to check the worker. For a local SQLite server, run these commands in a
second terminal from the project root with the same environment as the server.

```sh
source .venv/bin/activate
docker compose up -d redis
celery -A config worker --pool=solo --loglevel=INFO
```

The local default for CELERY_BROKER_URL is redis://127.0.0.1:6379/1.
Compose uses redis://redis:6379/0 inside its network. Use a separate broker
or Redis database for each environment so jobs reach the correct worker.

Choose **Prepare PDF** or send a PDF to your account email. Use **Refresh
status** to see your five latest jobs in this cafe. The worker uses the
selected dates and the ledger at processing time. It checks membership
and the recipient address before emailing. Only the requester with ongoing
report access can download a saved PDF. A failed job can be submitted again.

The development console backend writes the email and attachment to the worker
log. Use demo data only. For real email, set EMAIL_BACKEND to
`django.core.mail.backends.smtp.EmailBackend` and configure DEFAULT_FROM_EMAIL,
EMAIL_HOST, EMAIL_PORT, EMAIL_USE_TLS, EMAIL_HOST_USER and EMAIL_HOST_PASSWORD
in the private environment. Restart both processes. Backend acceptance does
not guarantee inbox delivery. Saved PDFs remain in the application database.

Run `python -m pytest tests/test_reports.py --no-cov` for focused checks.
The dashboard uses bundled Chart.js 4.5.1 and Bootstrap 5.3.3 with their MIT
licenses in the corresponding app's static/vendor directory. When updating
either file, update its template integrity hash and rerun the asset test.

## Subscription and billing

Run `python manage.py migrate` before serving the application. Existing cafes
start a 14-day Basic trial at migration. New cafes start at creation. Owners
open **Manage subscription** from the workspace at `/t/<slug>/subscription/`.
The page shows the expiry in IST, current usage and ten recent payments.

| Default plan | INR per 30 days | Active staff | Bills per calendar month |
| --- | ---: | ---: | ---: |
| Basic | 499 | 5 | 1,000 |
| Pro | 999 | 20 | 5,000 |

These sample prices and limits live in the global Plan table. Changing a plan
affects every cafe on it. Staff limits count enabled managers and cashiers,
including reactivations. Bills count once by issue date in Asia/Kolkata,
including cancelled and refunded invoices. Replaying a successful checkout
does not consume another slot. Renewing does not reset usage. PostgreSQL
serializes competing writes for the last slot using the cafe row.

After expiry the workspace allows reading, direct downloads, sign-out and
owner renewal. Other cafe writes, including queued exports, return HTTP 403.
An expired cafe must select a plan that accommodates existing usage.

### Local Razorpay simulation

The default `RAZORPAY_MOCK=False` disables checkout for subscriptions.
For development only, set `RAZORPAY_MOCK=True` in .env and restart the app
or recreate the Compose web container. Enabling this allows owners to grant
paid access without transferring money. No live gateway is connected.

Choose **Simulate failure** to check that the term stays unchanged, or
simulate a successful payment. The server checks the signed offer, owner,
cafe, current revision and plan terms. Offers expire after 15 minutes.
A successful payment adds 30 days to the trial or remaining same-plan term.
Expired plans restart from payment time. Paid upgrades convert remaining
time at the listed price ratio. Paid downgrades wait until expiry.
Each successful simulation creates a payment record and audit event.

Run `python -m pytest -q tests/test_subscriptions.py tests/test_staff.py tests/test_checkout.py --no-cov`
for focused checks. Use the full Compose suite above for concurrent writes.
SQLite skips five PostgreSQL locking tests.

## REST API v1

Install the updated requirements and run `python manage.py migrate`. Rebuild
both app containers if using Compose. Open **API access** in the cafe
workspace after signing in with a password. Tablet PIN sessions cannot
manage tokens. **Create token** displays a secret once. Store it securely,
use HTTPS outside local development and send it only in the Authorization
header. Each membership has one token valid for eight hours. Replacing or
revoking it invalidates the old token immediately. The database stores its
SHA-256 digest. Changing the password, PIN or role invalidates authentication.

Swagger UI at `/api/docs/` uses local assets. Select **Authorize**, paste only
the token and supply the matching cafe slug for each operation. The public
schema at `/api/schema/` describes the endpoints. Cafe data always requires
a bearer token, even in a browser with an active session. Swagger checkout
requests write actual POS records. Use a demo cafe for experiments.

Example for a local demo cafe in Bash, using a hidden prompt for the token.

```bash
read -rs -p "API token " CAFE_TOKEN
printf '\n'
BASE=http://127.0.0.1:8010/api/v1/demo
curl -fsS -H "Authorization: Bearer $CAFE_TOKEN" "$BASE/menu/?q=Espresso"
unset CAFE_TOKEN
```

All routes below are relative to `/api/v1/<cafe>/`. Lists return 25 records
per page with count, next, previous and results. Monetary values use decimal
strings in INR. Send JSON request bodies.

| Method | Route | Behavior |
| --- | --- | --- |
| GET | menu/ | Search q by name or code, filter by category name and available=true or false |
| GET | menu/{id}/ | Item with GST, variants and add-ons |
| GET | bills/ | Filter by q, start, end, cashier ID, payment or status |
| GET | bills/{id}/ | Invoice snapshot, payment details and adjusted totals |
| POST | bills/review/ | Validate the cart and return totals and a signed ten-minute quote |
| POST | bills/ | Submit the quote token and payments to the same checkout service as POS |
| GET | reports/ | Sales totals and breakdowns for inclusive IST dates start and end, grouped by interval day, week or month |

Cashiers see available items and their own open-shift bills. The payment
response includes the immediate receipt even without an open shift.
Owners and managers can also see unavailable items, all cafe bills and
sales reports. Archived items are excluded. An expired subscription blocks
checkout and new token creation. Existing tokens can still read within
their scope and the user can revoke them.

For checkout, generate a fresh UUID for each order and use the actual menu
item ID. A review request might look like this.

```json
{"checkout_id":"3164b15c-51c6-4cdb-88c1-93b6e3c1bf47","mode":"dine","lines":[{"id":1,"qty":2}]}
```

Check the returned total before paying. Submit the returned token with
one to three payment modes. For example, a customer paying ₹200 in cash
on a ₹180 order receives ₹20 change.

```json
{"token":"REPLACE_WITH_REVIEW_TOKEN","payments":[{"mode":"cash","amount":"200.00"}]}
```

Retry a lost payment response with the same token and payment details.
UPI and card require references and use simulated verification. Use the
POS for manager-approved discounts, refunds and cancellations. Menu edits
remain in the management UI. Invalid input returns 400, missing or invalid
credentials 401, denied operations 403 and inaccessible records 404.

```sh
python manage.py spectacular --file /tmp/cafe-openapi.yml --validate --fail-on-warn
python -m pytest tests/test_api.py -q --no-cov
```

## Phase 13 • Audit and backup

Apply `python manage.py migrate` before starting the upgraded app. Rebuild the
Compose services if using Docker. Sign in with the owner's password, then
choose **Audit log and backup** or visit `/t/<slug>/audit/`. PIN sessions,
cashiers and managers cannot open this page or download its files.

The newest 25 events appear first. Filter by inclusive IST dates, action,
actor, subject ID or detail text. **Export CSV** applies the filters to all
matching pages. The actor is the current username for a cafe membership,
with a user ID fallback. System events and unidentified login failures have
no actor. A subject can be a bill, menu entry, staff user or discount approver.

The log includes authentication, staff, shifts, setup, price changes,
discount approvals, issued bills, cancellations, refunds, token management,
subscription simulations and backup creation. New price events show the old
and new prices. New billing events show amounts. Earlier events keep their
original fields. The application rejects edits and deletions via the scoped
ORM. Administrators with direct database access can still modify the database.

### Business archive

Choose **Full cafe backup** and **Download backup ZIP**. This CSRF-protected
download remains available on an expired plan. Filters do not limit the ZIP.
A trusted operator can also create an archive from the server. Replace demo
with the desired slug and choose a fresh filename in a private directory.

```sh
python manage.py backup_cafe demo ./demo-backup.zip
python -m zipfile -t ./demo-backup.zip
```

The command creates a mode 0600 file on POSIX and refuses to overwrite files.
Keep backups outside the repository and public web directories. Archives are
unencrypted and include customer contact information, staff names and emails,
payment references and report PDFs. Encrypt them before storage or transfer.

The ZIP contains UTF-8 JSON Lines files and a versioned manifest with row
counts and SHA-256 checksums. Validate each uncompressed file against its
manifest entry before using it. These checks detect corruption, but do not
authenticate the archive. Binary fields use a base64 object. Decimal amounts
are strings. Original record IDs preserve relationships across files.

The snapshot includes cafe settings, staff memberships, shifts, catalog and
options, held carts, invoice sequences, bills, payments, adjustments, activity,
subscriptions, referenced plans and stored reports. It excludes passwords,
PIN hashes, API tokens, sessions and global login counters. Successful archive
creation adds a backup event after the snapshot. PostgreSQL uses repeatable
read for standalone exports. Allow temporary disk space for the ZIP.

This is a portable business data export. There is no automatic restore or
scheduled backup. Keep separate database backups for full system recovery.

### HTTPS settings and verification

Local HTTP development uses HTTPS_ONLY=False. On a server that receives HTTPS
directly, configure the real ALLOWED_HOSTS, a private SECRET_KEY, DEBUG=False
and HTTPS_ONLY=True for secure cookies, HTTP redirects and one hour of HSTS.
With a TLS proxy, ensure Django can reliably identify HTTPS requests before
enabling redirects. The local Compose HTTP health check is for development.

HSTS_INCLUDE_SUBDOMAINS and HSTS_PRELOAD default to false. Enable them only
after confirming every subdomain supports HTTPS and reviewing the long-term
commitment. Preload requires HSTS_SECONDS of at least 31536000 and subdomain
coverage. Setting the header does not submit a domain for browser preloading.

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --check
python -m pytest -q tests/test_audit.py tests/test_history.py tests/test_menu.py --no-cov
```

Run `python manage.py check --deploy` with actual deployment settings.
Review any warnings, including HSTS scope. Run the full SQLite and PostgreSQL
suites above for authentication, API permissions, CSRF and concurrency checks.

## Phase 14 • Floor and table management

Apply `python manage.py migrate` and restart the server or rebuild the
Compose services. Open **Tables** from the workspace or the POS header.
The board at `/t/<slug>/tables/` groups tables by floor and shows seat counts,
available and occupied totals, active order numbers, item counts, staff and
the last saved time. Use **Refresh** to see changes from other devices.

### Set up the dining room

Owners and managers can select **Add table**. Enter a floor name such as
Main hall or Patio, a table code and 1–100 seats. Use the same floor name to
group tables. Codes are uppercased and unique across the cafe. For example,
use M1 and P1 when two floors both have a first table. Edit an available
table to rename it, change seats, move floors or confirm removal. Historical
invoices retain the code printed at checkout.

A cafe without configured tables keeps manual table entry. Finish, discard
or convert any manual table holds to dine-in before adding the first table.
The first configured table switches POS to a dropdown. API table orders
then require an exact configured code in the table field. Removing the last
table restores manual entry.

### Service and checkout

1. Select **Start order** on an available table. Add items in POS and select
   **Hold** to mark it occupied. Opening POS alone does not reserve a table.
   An immediate payment without a hold is also supported.
2. Use **Resume order** to continue your saved cart. Select **Hold** again
   to save changes. To move a party, select another available table and
   hold again. Unsaved changes stay in the browser until navigation.
3. Pay to issue the receipt and free the table. A failed payment leaves the
   saved order intact. To release a table without charging, use **Held**
   in POS and confirm **Discard**.
4. Other cashiers can see occupancy summaries. Only the assigned user can
   resume the cart. An owner or manager can confirm **Take over order**
   to transfer it to themselves. The previous user's pending review expires
   and the transfer is recorded in the audit log.

Each table can have one saved order. The server checks the table revision
and current order again at checkout. PostgreSQL serializes competing writes
using the cafe lock. If a table changed, refresh the board and review the
current order. Expired subscriptions allow viewing only. The cafe backup
includes table definitions and held order assignments.

Run `python -m pytest -q tests/test_tables.py --no-cov` for focused tests.
Use `docker compose exec -T web python -m pytest -q tests/test_tables.py --no-cov`
to include the PostgreSQL race between two users claiming the same table.

## Phase 15 • Offline cash billing

Install the updated app, run `python manage.py migrate` and restart the
server. Rebuild containers for Compose. Use HTTPS or localhost with a
modern browser that supports service workers, Web Crypto and IndexedDB.

1. Sign in to the cafe, open your shift if applicable and open POS while
   online. Use **Offline setup** on a trusted device. Enter a separate,
   strong device passphrase of at least 12 characters. Save it privately.
   Use **Install** where offered or the browser's install menu. Prepare
   again inside the installed app if it has separate browser storage.
2. Go offline and choose dine-in or takeaway. Add menu items and review.
   **Save offline cash sale** records the cash amount and change on this
   device. The local reference is provisional. An invoice number is assigned
   only when the server accepts the order. Check the queue before taking
   another payment. A cart that has not been confirmed is not saved.
3. If reloading offline, reopen the same cafe POS URL, enter your username
   and unlock with the device passphrase. Offline access lasts up to eight
   hours from the last online preparation and ends by subscription expiry.
   Refresh online after any shift, menu or tax changes.
4. Keep the unlocked tab open. Sync runs on reconnect, on unlock and every
   30 seconds, or press **Sync now**. A closed app does not run background
   sync. If login expired, sign in to the same cafe and account, reopen
   POS and unlock again. Check the queue and bill history before closing
   the shift. Use **Lock and reload** before handing over the device.
5. If a price, tax, shift, quota or availability check fails, compare the
   saved order to the current menu and bill history. Resolve the cause and
   select **Retry this sale**. Use **Mark manually reconciled** only after
   accounting for the payment separately. This removes the local record.
   Never repeat a payment merely because the connection dropped.

Cash only is supported offline. Managed tables, saved holds, manager PIN
approvals, UPI, card and split payments need the online POS. If connectivity
drops during an online payment, verify its outcome before starting another
order. A stale menu can produce a conflict even when cash has been taken.

The worker caches only the generic POS shell for that cafe URL. The menu,
pricing profile and queued orders are stored in IndexedDB under the cafe
path and username, encrypted with AES-GCM and a PBKDF2-derived key. The
device passphrase is never sent to the server. Lost passphrases, clearing
site data, private browsing, storage eviction or losing the device can
permanently lose unsynced sales. Server backups cover accepted orders only.

Each sale has a client UUID. Sync checks the active membership, signed device
scope, shift, subscription, current server quote and payment. PostgreSQL
serializes checkout per cafe. A matching replay returns the existing bill,
even if the menu later changes. A changed payload with the same UUID is
rejected. The bill and OfflineSale acknowledgement commit together. Device
time is stored separately. Tax reporting, invoice numbering and quota usage
use the server issue date. Device clocks are not a trusted source of time.

### Offline checks

Run the full suites above, including the PostgreSQL concurrent retry test.
For optional JavaScript parity checks install Node.js. For the browser check
install Playwright and Chromium in a development environment. CHROMIUM can
point to a system Chromium binary and PLAYWRIGHT_PYTHON can select a separate
Python environment with Playwright installed. The browser script creates a
temporary SQLite database and local test server.

```sh
python -m pytest -q tests/test_offline.py --no-cov
python manage.py shell < scripts/check_offline_prices.py
python manage.py shell < scripts/check_offline_browser.py
```

## Phase 16 • Release checklist

The default Compose file is local development. Use the separate
`compose.production.yml` project for an HTTPS rehearsal. It starts with its
own PostgreSQL and Redis volumes. It does not copy the development database.
The Gunicorn image includes application code and static assets. Only the
NGINX TLS endpoint publishes a host port. Gunicorn and Celery use an
unprivileged account and read-only root filesystems. The migration service
must succeed before the web service starts.

**Launch limits.** The production profile accepts cash only. Live card,
UPI and SaaS payment collection are not connected. Mock subscription
activation is disabled. Arrange legitimate plan provisioning before trials
expire. Configure SMTP and verify delivery to a controlled inbox before
offering password reset or emailed reports. Complete tax, receipt, backup
retention and privacy reviews for the actual business. Test device storage,
printer output, expected traffic and recovery on the target infrastructure.

### Configure an isolated release

Use Docker Compose v2, a private host and a domain with a valid TLS
certificate. From the repository root, create a private environment file
once. Keep the environment, database dumps and private keys outside Git.

```sh
umask 077
test -e .env.production || cp deploy/production.example .env.production
openssl rand -hex 48
```

Generate **three different** random values with the last command for
POS_SECRET, DB_ADMIN_PASSWORD and APP_PASSWORD. Store them in the private
file and in your secret manager. Set POS_HOST to one hostname without a
scheme or port. Set TLS_CERT and TLS_KEY to absolute paths for the PEM
full chain and key. Set the SMTP host, STARTTLS port, credentials and sender.
Protect Docker daemon access since admins can read container environment
variables. The DB initialization script creates cafe_app only on first boot.
Rotate existing passwords in PostgreSQL and the environment together.

BIND_IP defaults to 127.0.0.1 and TLS_PORT to 8443. Use a designated host
interface and port 443 only when ready for external traffic. Point DNS to
that interface and restrict inbound access to the intended TLS endpoint.
Supply certificates and manage renewals on the host. Recreate the edge
container after replacing mounted certificate files. NGINX overwrites
forwarded scheme and client IP headers. Keep Gunicorn private. If another
proxy is introduced, review trusted IP handling and rate limits first.

```sh
release_compose() {
  docker compose --env-file .env.production -f compose.production.yml "$@"
}
release_compose config -q
release_compose build migrate
release_compose up -d --no-build
release_compose ps -a
release_compose logs --tail=30 migrate web worker
release_compose exec -T web python manage.py migrate --check
release_compose exec -T web python manage.py check --deploy
release_compose exec -T worker celery -A config inspect ping
```

For a private package issuer, the equivalent manual build uses
`docker build --target runtime --secret id=ca,src=/etc/ssl/certs/ca-certificates.crt -t cafe-pos:release .`.
Keep a versioned POS_IMAGE tag for each release and record its digest.
With a custom POS_IMAGE, pass that tag to the manual build as well.

The expected migrate exit code is zero. Default HSTS scope leaves W005
and W021 for operator review. See the HTTPS section above before opting in
to subdomains or preload. Run the following from a trusted client, replacing
the example origin with the configured host and port. For a private staging
CA append `--ca /path/to/ca.pem`.

```sh
python scripts/verify_release.py https://pos.example.org
```

Run the full SQLite and PostgreSQL suites using the development environment
before releasing. Include the offline browser and price checks above.
Validate the schema with `python manage.py spectacular --file /tmp/pos-schema.yml --validate --fail-on-warn`.
In staging, exercise signup, cash checkout, invoice PDF, audit export and a
background report. Confirm the secure session and CSRF cookies in the browser.

### Backup, restore rehearsal and rollback

Before upgrades retain the previous image, environment and certificate
configuration. Pause new writes and drain running jobs during incompatible
schema changes. Keep encrypted PostgreSQL dumps in access-controlled storage
off the host. Protect Redis volumes and reconcile pending report jobs after
recovery. A tenant ZIP alone cannot recover authentication or platform data.

```sh
umask 077
dump=$(mktemp /tmp/cafe-pos.XXXXXXXX)
release_compose exec -T db pg_dump -U postgres -Fc pos > "$dump"
release_compose exec -T db pg_restore --list < "$dump" > /dev/null
```

Test the following on an isolated recovery stack with a fresh database name.
The target stack must already have the cafe_app role. Never overwrite the
active database during a rehearsal.

```sh
release_compose exec -T db createdb -U postgres -O cafe_app recovery_check
release_compose exec -T db pg_restore -U postgres --role=cafe_app --no-owner --no-acl --exit-on-error -d recovery_check < "$dump"
release_compose exec -T db psql -U cafe_app -d recovery_check -c 'SELECT count(*), sum(total) FROM billing_bill'
```

Compare invoices, tenders, refunds, users and audit totals with the source
at snapshot time. Roll back to the prior image only if the schema is
compatible. Otherwise restore the matching snapshot on an isolated stack,
reconcile later transactions and verify health before switching traffic.
Retain the original volumes until recovery is confirmed. Schedule monitoring
for failed jobs, HTTP errors, free disk, certificate expiry and backup age.

## Supabase PostgreSQL

Use a fresh project and a dedicated database login with permission to create
its own schema. In the SQL editor run deploy/supabase.sql as that login.
Keep cafe_pos out of the Data API exposed schemas. Use Connect → Session
pooler (5432), with that role's username including the project suffix and
a percent-encoded password. Store the URI only in SUPABASE_DB_URL in a
private .env or runtime secret. TLS is required. Keep DEBUG=False.

For a shell deployment export USE_SUPABASE=true for migrations, web and
worker. Run python manage.py migrate --plan, then python manage.py migrate
and python manage.py migrate --check. Check current_schema() is cafe_pos.
Use USE_SUPABASE=false for local tests. Never run pytest on the hosted DB.

For Compose use a fresh project name and add -f compose.supabase.yml after
-f compose.production.yml on each release command (Compose 2.24.4+).
Keep the base file's required variables populated with independent random
values for the unused local passwords. The override excludes the local DB.
Use the hosted database's backups and rehearse restoring them separately.
This creates empty tables. Existing data requires a separate transfer.
