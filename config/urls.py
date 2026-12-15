from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from django.contrib.auth import views as auth
from apps.accounts import views
from apps.billing.history import detail, history
from apps.billing.invoices import invoice, pay
from apps.billing.pos import pos, pos_photo
from apps.billing.views import preview
from apps.reports.views import dashboard, job_pdf
from apps.core.views import health
from apps.tenants import onboarding
from apps.tenants.views import workspace

from apps.subscriptions.views import subscription

from apps.api.access import access
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from apps.audit import views as audit

from apps.billing import tables

from apps.billing import offline

from apps.billing import pwa

urlpatterns = [
    path("t/<slug:cafe>/pos/manifest.webmanifest", pwa.manifest),
    path("t/<slug:cafe>/pos/shell/", pwa.shell),
    path("t/<slug:cafe>/pos/sw.js", TemplateView.as_view(template_name="billing/worker.js", content_type="application/javascript")),
    path("t/<slug:tenant_slug>/pos/session/", offline.session),
    path("t/<slug:tenant_slug>/pos/sync/", offline.sync, name="offline_sync"),
    path("t/<slug:tenant_slug>/tables/", tables.board, name="tables"),
    path("t/<slug:tenant_slug>/tables/new/", tables.edit, name="table_add"),
    path("t/<slug:tenant_slug>/tables/<int:pk>/", tables.edit, name="table_edit"),
    path("t/<slug:tenant_slug>/audit/", audit.dashboard, name="audit"),
    path("t/<slug:tenant_slug>/audit/backup/", audit.backup, name="cafe_backup"),
    path("api/v1/<slug:cafe>/", include("apps.api.urls")),
    path("t/<slug:tenant_slug>/api-access/", access, name="api_access"),
    path("api/schema/", SpectacularAPIView.as_view(authentication_classes=[]), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema", authentication_classes=[]), name="swagger"),
    path("t/<slug:tenant_slug>/subscription/", subscription, name="subscription"),
    path("t/<slug:tenant_slug>/reports/", dashboard, name="reports"),
    path("t/<slug:tenant_slug>/reports/<int:pk>/pdf/", job_pdf, name="report_pdf"),
    path("t/<slug:tenant_slug>/bills/", history, name="bill_history"),
    path("t/<slug:tenant_slug>/bills/<int:pk>/", detail, name="bill_detail"),
    path("t/<slug:tenant_slug>/pos/pay/", pay, name="pay"),
    path("t/<slug:tenant_slug>/invoice/<int:pk>/", invoice, name="invoice"),
    path("t/<slug:tenant_slug>/pos/", pos, name="pos"),
    path("t/<slug:tenant_slug>/pos/photo/<int:pk>/", pos_photo, name="pos_photo"),
    path("t/<slug:tenant_slug>/pricing/", preview, name="pricing"),
    path("t/<slug:tenant_slug>/menu/", include("apps.menu.urls")),
    path("signup/", onboarding.signup, name="signup"),
    path("t/<slug:tenant_slug>/setup/<str:step>/", onboarding.setup, name="setup"),
    path("t/<slug:tenant_slug>/logo/", onboarding.logo, name="cafe_logo"),
    path("login/", views.sign_in, name="login"),
    path("reset/", auth.PasswordResetView.as_view(template_name="accounts/form.html", email_template_name="accounts/email.txt"), name="password_reset"),
    path("reset/sent/", auth.PasswordResetDoneView.as_view(template_name="accounts/sent.html"), name="password_reset_done"),
    path("reset/<uidb64>/<token>/", auth.PasswordResetConfirmView.as_view(template_name="accounts/form.html", success_url="/login/"), name="password_reset_confirm"),
    path("t/<slug:tenant_slug>/logout/", views.sign_out, name="logout"),
    path("t/<slug:tenant_slug>/staff/", views.staff, name="staff"),
    path("t/<slug:tenant_slug>/staff/<int:pk>/", views.change_staff, name="change_staff"),
    path("t/<slug:tenant_slug>/shift/<str:action>/", views.shift, name="shift"),
    path("t/<slug:tenant_slug>/", workspace, name="workspace"),
    path("", TemplateView.as_view(template_name="home.html", extra_context={"production": settings.PRODUCTION}), name="home"),
    path("health/", health, name="health"),
    path("admin/", admin.site.urls),
]
