from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.accounts.views import health

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", health, name="health"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    path("api/", include("apps.accounts.urls")),
    path("api/", include("apps.providers.urls")),
    path("api/", include("apps.clusters.urls")),
    path("api/", include("apps.inventory.urls")),
    path("api/", include("apps.costs.urls")),
    path("api/", include("apps.recommendations.urls")),
    path("api/", include("apps.audit.urls")),
    path("api/", include("apps.ai.urls")),
    path("api/", include("apps.tasks.urls")),
]
