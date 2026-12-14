# Cafe POS • Phase 2

Cafe workspaces now require an active membership. Staff roles, cafe signup,
billing and demo accounts are future phases. Use development data only.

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
Bootstrap CSS loads from jsDelivr. GET /health/ runs SELECT 1 and returns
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
- templates/ contains the Bootstrap base and landing page.
- tests/ exercises the foundation on either database.

## Cafe workspaces

Apply migrations with `python manage.py migrate`. For Compose, rebuild and
start the web service as above. To try a workspace before staff login is
available, create a local superuser, then run `python manage.py shell` (or
`docker compose exec web python manage.py shell` in Compose) and enter:

```python
from django.contrib.auth import get_user_model
from apps.tenants.context import tenant_scope
from apps.tenants.models import Tenant, Membership

user = get_user_model().objects.get(username=input("Local admin username: "))
cafe, _ = Tenant.objects.get_or_create(slug="coffee-house", defaults={"name": "Coffee House"})
with tenant_scope(cafe):
    Membership.objects.get_or_create(user=user)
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
