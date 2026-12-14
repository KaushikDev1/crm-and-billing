from django.contrib import admin
from django.urls import path
from django.views.generic import TemplateView

from apps.core.views import health
from apps.tenants.views import workspace

urlpatterns = [
    path("t/<slug:tenant_slug>/", workspace, name="workspace"),
    path("", TemplateView.as_view(template_name="home.html"), name="home"),
    path("health/", health, name="health"),
    path("admin/", admin.site.urls),
]
